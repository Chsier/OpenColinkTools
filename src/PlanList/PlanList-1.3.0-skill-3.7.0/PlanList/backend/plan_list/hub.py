"""Recent PlanList workspace catalog for the human preview shell."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import PlanListError

MAX_RECENT_WORKSPACES = 12


class RecentWorkspaces:
    def __init__(self, runtime_root: Path) -> None:
        self.root = Path(runtime_root).expanduser().resolve()
        self.path = self.root / "recent-workspaces.json"

    def list(self) -> list[dict[str, Any]]:
        items = self._read()
        available = []
        for item in items:
            workspace = Path(str(item.get("path", "")))
            if self._is_planlist_workspace(workspace):
                available.append(
                    {
                        "name": workspace.name or str(workspace),
                        "path": str(workspace),
                        "last_opened_at": item.get("last_opened_at", ""),
                    }
                )
        if len(available) != len(items):
            self._write(available)
        return available

    def remember(self, workspace: Path) -> list[dict[str, Any]]:
        workspace = Path(workspace).expanduser().resolve()
        if not self._is_planlist_workspace(workspace):
            raise PlanListError(
                "workspace.planlist_missing",
                f"目录中没有可预览的 .planlist：{workspace}",
                status=404,
            )
        existing = [
            item
            for item in self.list()
            if Path(str(item["path"])) != workspace
        ]
        updated = [
            {
                "name": workspace.name or str(workspace),
                "path": str(workspace),
                "last_opened_at": datetime.now().astimezone().isoformat(
                    timespec="seconds"
                ),
            },
            *existing,
        ][:MAX_RECENT_WORKSPACES]
        self._write(updated)
        return updated

    def forget(self, workspace: Path | str) -> list[dict[str, Any]]:
        candidate = Path(workspace).expanduser().resolve()
        updated = [
            item
            for item in self.list()
            if Path(str(item.get("path", ""))).resolve() != candidate
        ]
        self._write(updated)
        return updated

    def _read(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return []
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict)]

    def _write(self, items: list[dict[str, Any]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {"version": 1, "items": items},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        temporary.replace(self.path)

    @staticmethod
    def _is_planlist_workspace(workspace: Path) -> bool:
        return (
            workspace.is_dir()
            and (workspace / ".planlist" / "planlist.sqlite3").is_file()
        )
