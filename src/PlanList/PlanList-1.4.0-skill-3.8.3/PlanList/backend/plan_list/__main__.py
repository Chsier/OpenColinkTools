"""Command-line entry point for PlanList."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from .db import Database
from .http_server import PlanListHTTPServer, workspace_open_notice
from .models import PlanListError
from .queries import Queries


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plan_list")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("init", "backup"):
        command = sub.add_parser(name)
        command.add_argument("--workspace", type=Path, required=True)
        command.add_argument("--json", action="store_true")

    check = sub.add_parser("check")
    check.add_argument("--workspace", type=Path, required=True)
    check.add_argument("--refs", action="store_true")
    check.add_argument("--json", action="store_true")

    restore = sub.add_parser("restore")
    restore.add_argument("--workspace", type=Path, required=True)
    restore.add_argument("--from", dest="source", type=Path, required=True)
    restore.add_argument("--confirmed-by-user", action="store_true")
    restore.add_argument("--json", action="store_true")

    serve = sub.add_parser("serve")
    serve.add_argument("--workspace", type=Path, required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--open", dest="open_browser", action="store_true")
    serve.add_argument("--exit-after-browser", action="store_true")
    serve.add_argument("--fallback-workspace", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "serve":
            try:
                server = PlanListHTTPServer(
                    args.workspace,
                    host=args.host,
                    port=args.port,
                    exit_after_browser=args.exit_after_browser,
                )
            except Exception as error:
                if args.fallback_workspace is None:
                    raise
                fallback = Path(args.fallback_workspace).expanduser().resolve()
                fallback.mkdir(parents=True, exist_ok=True)
                notice = workspace_open_notice(args.workspace, error)
                notice["message"] = (
                    f"{notice['message']}已打开 PlanList 启动器工作区。"
                )
                print(
                    f"[警告] 无法载入工程 {notice['requested_path']}：{error}",
                    file=sys.stderr,
                )
                try:
                    server = PlanListHTTPServer(
                        fallback,
                        host=args.host,
                        port=args.port,
                        exit_after_browser=args.exit_after_browser,
                        startup_notice=notice,
                    )
                except Exception as fallback_error:
                    raise PlanListError(
                        "workspace.fallback_failed",
                        f"启动器工作区也无法打开: {fallback_error}",
                        status=500,
                    ) from fallback_error
            server.start()
            print(f"PlanList 地址：{server.url}")
            if server.startup_notice:
                print(f"启动器工作区：{server.workspace}")
                print("原工程载入失败，请在前端选择其他工程。")
            else:
                print(f"工作区：{server.workspace}")
            if args.exit_after_browser:
                print("关闭预览页面后，本地服务会自动退出。")
            if args.open_browser:
                webbrowser.open(server.url)
            try:
                server.wait()
            except KeyboardInterrupt:
                pass
            finally:
                server.stop()
            return 0

        database = Database(args.workspace)
        database.initialize()
        if args.command == "restore":
            payload = {
                "ok": True,
                **database.restore(
                    args.source, confirmed_by_user=args.confirmed_by_user
                ),
            }
        if args.command == "init":
            payload = {"ok": True, "workspace": database.meta(), "database": str(database.path)}
        elif args.command == "check":
            result = database.integrity_check()
            payload = {"ok": result == "ok", "integrity": result}
            if args.refs:
                refs = Queries(database).structure_report()
                payload["refs"] = refs
                payload["ok"] = payload["ok"] and refs["ok"]
        elif args.command == "backup":
            target = database.backup()
            payload = {"ok": True, "backup": str(target)}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif payload.get("ok"):
            print("ok")
        else:
            print(payload)
        return 0 if payload.get("ok") else 1
    except PlanListError as error:
        payload = error.as_dict()
        if getattr(args, "json", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[{error.code}] {error.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
