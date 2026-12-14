#!/usr/bin/env python3
"""Probe the current workspace's PlanList API or locate its local runtime.

This helper never scans sibling projects. It only checks the explicit API URL,
the current workspace path, PLANLIST_HOME, and the installed CLI name.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_API = "http://127.0.0.1:8766/api/v1"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def emit(payload: dict[str, Any], exit_code: int) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


def normalize(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def available_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def serve_descriptor(runtime: Path, workspace: Path) -> dict[str, Any] | None:
    backend = runtime / "backend"
    if not (backend / "plan_list" / "__main__.py").is_file():
        return None
    port = available_loopback_port()
    return {
        "python": sys.executable,
        "pythonpath": str(backend),
        "host": "127.0.0.1",
        "port": port,
        "api_url": f"http://127.0.0.1:{port}/api/v1",
        "argv": [
            "-B",
            "-m",
            "plan_list",
            "serve",
            "--workspace",
            str(workspace),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
    }


def api_workspace(api_url: str) -> dict[str, Any]:
    url = api_url.rstrip("/") + "/workspace"
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=1.5) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not payload.get("ok"):
        raise ValueError("API /workspace returned an invalid envelope")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("API /workspace returned no data object")
    return data


def runtime_candidate(explicit: str | None) -> tuple[str, str] | None:
    if explicit:
        path = normalize(explicit)
        return ("path", str(path)) if path.is_dir() else ("invalid", str(path))
    env_home = os.environ.get("PLANLIST_HOME")
    if env_home:
        path = normalize(env_home)
        return ("path", str(path)) if path.is_dir() else ("invalid", str(path))
    for command_name in ("plan-list", "plan_list"):
        command = shutil.which(command_name)
        if command:
            return "command", command
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--api-url", default=DEFAULT_API)
    parser.add_argument("--runtime")
    parser.add_argument("--skip-api", action="store_true")
    args = parser.parse_args(argv)

    workspace = normalize(args.workspace)
    if not workspace.is_dir():
        return emit(
            {
                "status": "workspace_invalid",
                "workspace_path": str(workspace),
                "message": "当前工程目录不存在或不是目录",
            },
            2,
        )

    if not args.skip_api:
        try:
            data = api_workspace(args.api_url)
        except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError):
            data = None
        if data is not None:
            api_path = data.get("workspace_path")
            if not isinstance(api_path, str) or not api_path:
                return emit(
                    {
                        "status": "api_incompatible",
                        "api_url": args.api_url,
                        "workspace_path": str(workspace),
                        "message": "API 未返回 workspace_path，无法安全确认工程身份",
                    },
                    4,
                )
            resolved_api_path = normalize(api_path)
            if resolved_api_path != workspace:
                return emit(
                    {
                        "status": "workspace_mismatch",
                        "api_url": args.api_url,
                        "workspace_path": str(workspace),
                        "api_workspace_path": str(resolved_api_path),
                        "message": "API 指向其他工程；停止操作",
                    },
                    3,
                )
            return emit(
                {
                    "status": "api_ready",
                    "api_url": args.api_url,
                    "workspace_path": str(workspace),
                    "schema_version": data.get("schema_version"),
                    "application_version": data.get("application_version"),
                },
                0,
            )

    candidate = runtime_candidate(args.runtime)
    if candidate is None:
        return emit(
            {
                "status": "runtime_not_found",
                "workspace_path": str(workspace),
                "message": (
                    "未找到 PlanList runtime。请安装 PlanList，或设置 PLANLIST_HOME，"
                    "或通过 --runtime 明确提供位置。"
                ),
            },
            2,
        )
    kind, value = candidate
    if kind == "invalid":
        return emit(
            {
                "status": "runtime_invalid",
                "workspace_path": str(workspace),
                "runtime": value,
                "message": "指定或 PLANLIST_HOME 指向的 runtime 目录不存在",
            },
            2,
        )
    result: dict[str, Any] = {
        "status": "launch_required",
        "workspace_path": str(workspace),
        "runtime_kind": kind,
        "runtime": value,
    }
    if kind == "path":
        launcher = Path(value) / "open-planlist.ps1"
        result["launcher"] = str(launcher) if launcher.is_file() else None
        serve = serve_descriptor(Path(value), workspace)
        if serve is not None:
            result["serve"] = serve
    return emit(result, 0)


if __name__ == "__main__":
    sys.exit(main())
