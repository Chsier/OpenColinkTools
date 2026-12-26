"""Local read-only viewer plus Agent JSON API over ThreadingHTTPServer."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from .api import ApiResponse, PlanListAPI
from .db import Database
from .hub import RecentWorkspaces
from .models import PlanListError, reject_unknown_fields
from .service import PlanListService

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
SCHEMA_ROOT = PROJECT_ROOT / "schemas"
LIFECYCLE_PING_SECONDS = 0.5
LIFECYCLE_MONITOR_SECONDS = 0.1
LIFECYCLE_TIMEOUT_SECONDS = 1.5
LIFECYCLE_STARTUP_TIMEOUT_SECONDS = 30.0


def workspace_open_notice(
    workspace: Path | str,
    error: Exception,
) -> dict[str, Any]:
    requested = Path(workspace).expanduser().resolve()
    message = error.message if isinstance(error, PlanListError) else str(error)
    return {
        "kind": "workspace_open_failed",
        "title": "工程无法打开",
        "message": f"{message}。当前页面保持可用，请选择其他工程。",
        "requested_path": str(requested),
        "error_code": (
            error.code
            if isinstance(error, PlanListError)
            else "workspace.open_failed"
        ),
    }


def workspace_init_notice(
    workspace: Path | str,
    error: Exception,
) -> dict[str, Any]:
    requested = Path(workspace).expanduser().resolve()
    message = error.message if isinstance(error, PlanListError) else str(error)
    return {
        "kind": "workspace_init_failed",
        "title": "工程初始化失败",
        "message": f"{message}。未修改目标目录，请选择其他文件夹重试。",
        "requested_path": str(requested),
        "error_code": (
            error.code
            if isinstance(error, PlanListError)
            else "workspace.initialize_failed"
        ),
    }


def choose_directory(initial_dir: Path | None = None) -> Path | None:
    """Open a native folder picker on the local host."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askdirectory(
            parent=root,
            title="选择要创建 .planlist 的工程文件夹",
            initialdir=str(initial_dir or Path.home()),
            mustexist=True,
        )
    finally:
        root.destroy()
    return Path(selected).expanduser().resolve() if selected else None


class LifecycleTracker:
    def __init__(self, shutdown_grace: float, startup_timeout: float) -> None:
        self.shutdown_grace = float(shutdown_grace)
        self.startup_timeout = float(startup_timeout)
        self.started_at = time.monotonic()
        self.last_empty_at: float | None = None
        self.connected_once = False
        self.active_clients: set[str] = set()
        self._lock = threading.Lock()

    def connect(self, client_id: str) -> None:
        with self._lock:
            self.connected_once = True
            self.active_clients.add(client_id)
            self.last_empty_at = None

    def disconnect(self, client_id: str) -> None:
        with self._lock:
            self.active_clients.discard(client_id)
            if not self.active_clients:
                self.last_empty_at = time.monotonic()

    def should_shutdown(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        with self._lock:
            if self.active_clients:
                return False
            if self.connected_once:
                return (
                    self.last_empty_at is not None
                    and current - self.last_empty_at >= self.shutdown_grace
                )
            return current - self.started_at >= self.startup_timeout


class PlanListHTTPServer:
    def __init__(
        self,
        workspace: Path,
        *,
        host: str = "127.0.0.1",
        port: int = 8766,
        exit_after_browser: bool = False,
        lifecycle_timeout_seconds: float = LIFECYCLE_TIMEOUT_SECONDS,
        lifecycle_monitor_seconds: float = LIFECYCLE_MONITOR_SECONDS,
        lifecycle_ping_seconds: float = LIFECYCLE_PING_SECONDS,
        lifecycle_startup_timeout_seconds: float = LIFECYCLE_STARTUP_TIMEOUT_SECONDS,
        runtime_root: Path | None = None,
        startup_notice: dict[str, Any] | None = None,
        folder_picker: Callable[[Path | None], Path | None] | None = None,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        self.host = host
        self.port = int(port)
        self.exit_after_browser = bool(exit_after_browser)
        self.startup_notice = (
            dict(startup_notice) if startup_notice is not None else None
        )
        self.folder_picker = folder_picker or choose_directory
        self.lifecycle_monitor_seconds = float(lifecycle_monitor_seconds)
        self.lifecycle_ping_seconds = float(lifecycle_ping_seconds)
        if (
            lifecycle_timeout_seconds <= 0
            or self.lifecycle_monitor_seconds <= 0
            or self.lifecycle_ping_seconds <= 0
        ):
            raise ValueError("lifecycle durations must be positive")
        self.database = Database(self.workspace)
        self.service = PlanListService(self.database)
        self.api = PlanListAPI(self.service)
        runtime_override = os.environ.get("PLANLIST_RUNTIME_ROOT", "").strip()
        configured_runtime_root = (
            Path(runtime_root).expanduser().resolve()
            if runtime_root is not None
            else (
                Path(runtime_override).expanduser().resolve()
                if runtime_override
                else PROJECT_ROOT / ".runtime"
            )
        )
        self.recent_workspaces = RecentWorkspaces(configured_runtime_root)
        self.recent_workspaces.remember(self.workspace)
        self._api_lock = threading.RLock()
        self.browser_exited = False
        self.lifecycle = LifecycleTracker(
            lifecycle_timeout_seconds,
            lifecycle_startup_timeout_seconds,
        )
        self._stop_event = threading.Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lifecycle_thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{host}:{self.port}/"

    def start(self) -> None:
        self._stop_event.clear()
        self._httpd = ThreadingHTTPServer(
            (self.host, self.port), self._make_handler()
        )
        self._httpd.daemon_threads = True
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="plan-list-http",
            daemon=True,
        )
        self._thread.start()
        if self.exit_after_browser:
            self._lifecycle_thread = threading.Thread(
                target=self._monitor_lifecycle,
                name="plan-list-lifecycle",
                daemon=True,
            )
            self._lifecycle_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
        self._thread = None
        lifecycle_thread = self._lifecycle_thread
        if (
            lifecycle_thread is not None
            and lifecycle_thread is not threading.current_thread()
        ):
            lifecycle_thread.join(timeout=2)
            self._lifecycle_thread = None

    def wait(self) -> None:
        if self._thread is not None:
            self._thread.join()

    def hub_state(self) -> dict[str, Any]:
        with self._api_lock:
            return {
                "current": {
                    "name": self.workspace.name or str(self.workspace),
                    "path": str(self.workspace),
                },
                "recent": self.recent_workspaces.list(),
                "notice": self.startup_notice,
            }

    def switch_workspace(self, workspace: Path | str) -> dict[str, Any]:
        candidate = Path(workspace).expanduser().resolve()
        try:
            database = Database(candidate)
            if not database.path.is_file():
                raise PlanListError(
                    "workspace.planlist_missing",
                    f"目录中没有可预览的 .planlist：{candidate}",
                    status=404,
                )
            service = PlanListService(database)
            api = PlanListAPI(service)
        except Exception as error:
            with self._api_lock:
                self.startup_notice = workspace_open_notice(candidate, error)
                return {
                    "current": {
                        "name": self.workspace.name or str(self.workspace),
                        "path": str(self.workspace),
                    },
                    "recent": self.recent_workspaces.list(),
                    "notice": self.startup_notice,
                }
        with self._api_lock:
            self.workspace = candidate
            self.database = database
            self.service = service
            self.api = api
            self.startup_notice = None
            self.recent_workspaces.remember(candidate)
            return {
                "current": {
                    "name": candidate.name or str(candidate),
                    "path": str(candidate),
                },
                "recent": self.recent_workspaces.list(),
                "notice": None,
            }

    def initialize_workspace(self, workspace: Path | str) -> dict[str, Any]:
        candidate = Path(workspace).expanduser().resolve()
        if not candidate.is_dir():
            raise PlanListError(
                "workspace.not_found",
                f"工程目录不存在或不是目录: {candidate}",
                status=404,
            )
        planlist = candidate / ".planlist"
        if planlist.exists() or planlist.is_symlink():
            raise PlanListError(
                "workspace.already_initialized",
                f"目录中已经存在 .planlist，拒绝覆盖: {candidate}",
                status=409,
            )

        database = Database(candidate)
        service = PlanListService(database)
        api = PlanListAPI(service)
        with self._api_lock:
            self.workspace = candidate
            self.database = database
            self.service = service
            self.api = api
            self.startup_notice = None
            self.recent_workspaces.remember(candidate)
            return {
                "current": {
                    "name": candidate.name or str(candidate),
                    "path": str(candidate),
                },
                "recent": self.recent_workspaces.list(),
                "notice": None,
                "initialized": True,
                "cancelled": False,
            }

    def initialize_workspace_request(
        self,
        workspace: Path | str | None,
    ) -> dict[str, Any]:
        candidate: Path | None = None
        try:
            if workspace is None:
                candidate = self.folder_picker(self.workspace)
                if candidate is None:
                    with self._api_lock:
                        return {
                            "current": {
                                "name": self.workspace.name or str(self.workspace),
                                "path": str(self.workspace),
                            },
                            "recent": self.recent_workspaces.list(),
                            "notice": self.startup_notice,
                            "initialized": False,
                            "cancelled": True,
                        }
            else:
                candidate = Path(workspace)
                if not candidate.is_absolute():
                    raise PlanListError(
                        "workspace.path_invalid",
                        "初始化路径必须是绝对路径",
                    )
            return self.initialize_workspace(candidate)
        except Exception as error:
            requested = candidate or self.workspace
            with self._api_lock:
                self.startup_notice = workspace_init_notice(requested, error)
                return {
                    "current": {
                        "name": self.workspace.name or str(self.workspace),
                        "path": str(self.workspace),
                    },
                    "recent": self.recent_workspaces.list(),
                    "notice": self.startup_notice,
                    "initialized": False,
                    "cancelled": False,
                }

    def forget_recent_workspace(self, workspace: Path | str) -> dict[str, Any]:
        with self._api_lock:
            self.recent_workspaces.forget(workspace)
            return {
                "current": {
                    "name": self.workspace.name or str(self.workspace),
                    "path": str(self.workspace),
                },
                "recent": self.recent_workspaces.list(),
                "notice": self.startup_notice,
            }

    def _monitor_lifecycle(self) -> None:
        while not self._stop_event.wait(self.lifecycle_monitor_seconds):
            if self.lifecycle.should_shutdown():
                self.browser_exited = self.lifecycle.connected_once
                print("浏览器预览页面已关闭，PlanList 服务自动退出。", flush=True)
                self.stop()
                return

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "PlanList/0.2"
            protocol_version = "HTTP/1.1"

            def do_GET(self):  # noqa: N802
                self._handle("GET")

            def do_POST(self):  # noqa: N802
                self._handle("POST")

            def do_PUT(self):  # noqa: N802
                self._handle("PUT")

            def do_PATCH(self):  # noqa: N802
                self._handle("PATCH")

            def do_DELETE(self):  # noqa: N802
                self._handle("DELETE")

            def do_OPTIONS(self):  # noqa: N802
                self.send_response(204)
                self.send_header("Allow", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _handle(self, method: str) -> None:
                if method == "GET" and self._serve_static():
                    return
                if method == "GET" and urlparse(self.path).path == "/api/v1/lifecycle":
                    self._lifecycle_stream()
                    return
                if (
                    method == "GET"
                    and urlparse(self.path).path == "/api/v1/hub/state"
                ):
                    self._json({"ok": True, "data": server.hub_state()}, status=200)
                    return
                body = {} if method == "GET" else self._read_json()
                if body is None:
                    self._json(
                        PlanListError(
                            "request.invalid_json",
                            "请求体必须是不超过 2MB 的 JSON object",
                        ).as_dict(),
                        status=400,
                    )
                    return
                try:
                    route = urlparse(self.path).path
                    if method == "POST" and route == "/api/v1/hub/select":
                        reject_unknown_fields(body, {"path"})
                        path = body.get("path")
                        if not isinstance(path, str) or not path.strip():
                            raise PlanListError(
                                "workspace.path_required",
                                "必须提供工程目录",
                            )
                        state = server.switch_workspace(path)
                        self._json({"ok": True, "data": state}, status=200)
                        return
                    if method == "POST" and route == "/api/v1/hub/initialize":
                        reject_unknown_fields(body, {"path"})
                        path = body.get("path")
                        if path is not None and (
                            not isinstance(path, str) or not path.strip()
                        ):
                            raise PlanListError(
                                "workspace.path_required",
                                "path 必须是非空绝对路径",
                            )
                        state = server.initialize_workspace_request(
                            path.strip() if isinstance(path, str) else None
                        )
                        self._json({"ok": True, "data": state}, status=200)
                        return
                    if method == "POST" and route == "/api/v1/hub/recent/remove":
                        reject_unknown_fields(body, {"path"})
                        path = body.get("path")
                        if not isinstance(path, str) or not path.strip():
                            raise PlanListError(
                                "workspace.path_required",
                                "必须提供工程目录",
                            )
                        state = server.forget_recent_workspace(path)
                        self._json({"ok": True, "data": state}, status=200)
                        return
                    if method == "POST" and route == "/api/v1/lifecycle/close":
                        query = parse_qs(urlparse(self.path).query)
                        client_id = (query.get("client_id") or [""])[-1].strip()
                        if client_id:
                            server.lifecycle.disconnect(client_id)
                        self._json({"ok": True}, status=200)
                        return
                    with server._api_lock:
                        response = server.api.dispatch(method, self.path, body)
                except PlanListError as error:
                    self._json(error.as_dict(), status=error.status)
                    return
                except ValueError as error:
                    self._json(
                        PlanListError("request.invalid", str(error)).as_dict(),
                        status=400,
                    )
                    return
                except sqlite3.IntegrityError as error:
                    self._json(
                        PlanListError(
                            "database.integrity", str(error), status=409
                        ).as_dict(),
                        status=409,
                    )
                    return
                except Exception as error:
                    self._json(
                        PlanListError(
                            "server.failed",
                            f"{type(error).__name__}: {error}",
                            status=500,
                        ).as_dict(),
                        status=500,
                    )
                    return
                self._send_response(response)

            def _lifecycle_stream(self) -> None:
                query = parse_qs(urlparse(self.path).query)
                client_id = (query.get("client_id") or [""])[-1].strip()
                if not client_id or len(client_id) > 128:
                    self._json(
                        PlanListError(
                            "presence.invalid_client",
                            "client_id 必须为 1-128 个字符",
                        ).as_dict(),
                        status=400,
                    )
                    return
                self.close_connection = False
                # Register before exposing response headers so a client that has
                # observed the SSE response can never race the lifecycle tracker.
                server.lifecycle.connect(client_id)
                try:
                    self.send_response(200)
                    self.send_header(
                        "Content-Type", "text/event-stream; charset=utf-8"
                    )
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(b"retry: 1000\nevent: ready\ndata: {}\n\n")
                    self.wfile.flush()
                    while not server._stop_event.wait(server.lifecycle_ping_seconds):
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    server.lifecycle.disconnect(client_id)
                    self.close_connection = True

            def _serve_static(self) -> bool:
                route = self.path.split("?", 1)[0]
                routes = {
                    "/": FRONTEND_ROOT / "index.html",
                    "/app.js": FRONTEND_ROOT / "app.js",
                    "/app.css": FRONTEND_ROOT / "app.css",
                    "/api/openapi.yaml": SCHEMA_ROOT / "api.openapi.yaml",
                    "/schemas/planlist.schema.json": (
                        SCHEMA_ROOT / "planlist.schema.json"
                    ),
                }
                target = routes.get(route)
                if target is None and route.startswith("/assets/"):
                    relative = route.removeprefix("/assets/").strip("/")
                    candidate = (FRONTEND_ROOT / "assets" / relative).resolve()
                    root = (FRONTEND_ROOT / "assets").resolve()
                    if root not in candidate.parents:
                        self.send_error(404)
                        return True
                    target = candidate
                if target is None:
                    return False
                if not target.is_file():
                    self.send_error(404)
                    return True
                content_type = {
                    ".html": "text/html; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".json": "application/json; charset=utf-8",
                    ".yaml": "application/yaml; charset=utf-8",
                }.get(target.suffix.lower(), "application/octet-stream")
                # The local viewer and backend ship together. Cached JavaScript
                # from an older run can otherwise keep a stale lifecycle model.
                self._file(target, content_type, cache="no-store")
                return True

            def _read_json(self) -> dict[str, Any] | None:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return None
                if length > 2_000_000:
                    return None
                if length == 0:
                    return {}
                try:
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError):
                    return None
                return data if isinstance(data, dict) else None

            def _send_response(self, response: ApiResponse) -> None:
                if response.file is not None:
                    self._file(
                        response.file,
                        response.content_type,
                        download_name=response.download_name,
                    )
                    return
                self._json(response.payload or {}, status=response.status)

            def _json(self, payload: dict[str, Any], *, status: int) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _file(
                self,
                path: Path,
                content_type: str,
                *,
                cache: str = "no-store",
                download_name: str = "",
            ) -> None:
                data = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", cache)
                if download_name:
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="{download_name}"',
                    )
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):  # noqa: A002
                if self.path.startswith(
                    ("/api/v1/revision", "/api/v1/lifecycle", "/api/v1/hub")
                ):
                    return
                super().log_message(format, *args)

        return Handler
