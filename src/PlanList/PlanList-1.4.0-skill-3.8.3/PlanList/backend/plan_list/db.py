"""SQLite schema creation, connections, transactions, and backups."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .models import APP_VERSION, SCHEMA_VERSION, PlanListError, new_public_id, now_iso


def _env_truthy(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


class Database:
    def __init__(
        self,
        workspace: Path,
        *,
        skip_outer_git_exclude: bool | None = None,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        self.root = self.workspace / ".planlist"
        self.path = self.root / "planlist.sqlite3"
        self.exports = self.root / "exports"
        self.backups = self.root / "backups"
        self.skip_outer_git_exclude = (
            _env_truthy("PLANLIST_SKIP_OUTER_EXCLUDE")
            if skip_outer_git_exclude is None
            else bool(skip_outer_git_exclude)
        )
        self.schema_file = (
            Path(__file__).with_name("migrations") / "003_initial.sql"
        )

    def initialize(self) -> None:
        if not self.workspace.is_dir():
            raise PlanListError(
                "workspace.not_found",
                f"workspace 不存在或不是目录: {self.workspace}",
                status=404,
            )

        self._reject_incompatible_existing_database()
        self.exports.mkdir(parents=True, exist_ok=True)
        self.backups.mkdir(parents=True, exist_ok=True)
        if not self.skip_outer_git_exclude:
            self._ensure_outer_exclude()

        with self.connection() as conn:
            current = self._schema_version(conn)
            if current == 0:
                conn.executescript(self.schema_file.read_text(encoding="utf-8"))
                self._upsert_meta(conn, "schema_version", str(SCHEMA_VERSION))
                current = SCHEMA_VERSION
            if current != SCHEMA_VERSION:
                raise PlanListError(
                    "database.schema_unsupported",
                    f"数据库 schema={current}，程序仅支持全新 schema={SCHEMA_VERSION}",
                    status=409,
                )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._upsert_meta(conn, "application_version", APP_VERSION)
            self._upsert_meta(conn, "schema_version", str(SCHEMA_VERSION))
            if not self._meta_value(conn, "created_at"):
                self._upsert_meta(conn, "created_at", now_iso())
            if not self._meta_value(conn, "workspace_id"):
                self._upsert_meta(conn, "workspace_id", new_public_id("ws"))
            workspace_id = str(self._meta_value(conn, "workspace_id"))
            conn.commit()
        self._write_workspace_locator(workspace_id)

    def _write_workspace_locator(self, workspace_id: str) -> None:
        """Expose the absolute path to the browser directory picker."""
        target = self.root / "workspace.json"
        payload = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "workspace_path": str(self.workspace),
        }
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if target.is_file() and target.read_text(encoding="utf-8") == serialized:
            return
        target.write_text(serialized, encoding="utf-8", newline="\n")

    def _reject_incompatible_existing_database(self) -> None:
        if not self.path.is_file():
            return
        conn = sqlite3.connect(
            f"file:{self.path.as_posix()}?mode=ro",
            uri=True,
            timeout=5.0,
        )
        try:
            has_meta = conn.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type='table' AND name='schema_meta'"
            ).fetchone()
            if has_meta:
                row = conn.execute(
                    "SELECT value FROM schema_meta WHERE key='schema_version'"
                ).fetchone()
                version = int(row[0]) if row else 0
                if version != SCHEMA_VERSION:
                    raise PlanListError(
                        "database.schema_unsupported",
                        "旧 PlanList 数据库不受支持；请使用全新 workspace",
                        status=409,
                        details={
                            "found_schema": version,
                            "required_schema": SCHEMA_VERSION,
                        },
                    )
                return

            user_tables = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
            ).fetchone()
            if user_tables:
                raise PlanListError(
                    "database.schema_unsupported",
                    "数据库没有可识别的 schema_meta；请使用全新 workspace",
                    status=409,
                )
        finally:
            conn.close()

    def _ensure_outer_exclude(self) -> None:
        result = subprocess.run(
            ["git", "-C", str(self.workspace), "rev-parse", "--show-toplevel"],
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            return
        root = Path(result.stdout.strip()).resolve()
        exclude_result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--git-path", "info/exclude"],
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        if exclude_result.returncode != 0:
            return
        exclude = Path(exclude_result.stdout.strip())
        if not exclude.is_absolute():
            exclude = root / exclude
        relative = (self.workspace / self.root.name).relative_to(root).as_posix()
        rule = f"/{relative}/"
        existing = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        if rule in existing.splitlines():
            return
        exclude.parent.mkdir(parents=True, exist_ok=True)
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        block = (
            f"{prefix}# plan-list local state (managed by plan-list skill)\n"
            f"{rule}\n"
        )
        with exclude.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(block)

    def connect(self, *, readonly: bool = False) -> sqlite3.Connection:
        if readonly:
            uri = f"file:{self.path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        else:
            self.root.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if not readonly:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def connection(self, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self.connect(readonly=readonly)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def meta(self) -> dict[str, str]:
        with self.connection(readonly=True) as conn:
            rows = conn.execute("SELECT key, value FROM schema_meta").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def workspace_id(self) -> str:
        return self.meta()["workspace_id"]

    def state_get(self, key: str, default=None):
        with self.connection(readonly=True) as conn:
            row = conn.execute(
                "SELECT value_json FROM workspace_state WHERE key=?",
                (key,),
            ).fetchone()
        return json.loads(row["value_json"]) if row else default

    def backup(self, destination: Path | None = None) -> Path:
        if not self.path.is_file():
            raise PlanListError(
                "workspace.not_initialized",
                "数据库尚未初始化",
                status=404,
            )
        self.backups.mkdir(parents=True, exist_ok=True)
        target = (
            Path(destination).expanduser().resolve()
            if destination is not None
            else self.backups
            / (
                "planlist-"
                f"{datetime.now().astimezone():%Y%m%d-%H%M%S-%f}.sqlite3"
            )
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.connection(readonly=True) as source:
            dest = sqlite3.connect(target)
            try:
                source.backup(dest)
            finally:
                dest.close()
        return target

    def list_backups(self) -> list[dict[str, object]]:
        self.backups.mkdir(parents=True, exist_ok=True)
        result = []
        for path in self.backups.glob("*.sqlite3"):
            if not path.is_file():
                continue
            stat = path.stat()
            result.append(
                {
                    "name": path.name,
                    "path": str(path.resolve()),
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(
                        stat.st_mtime
                    ).astimezone().isoformat(timespec="seconds"),
                }
            )
        return sorted(
            result,
            key=lambda item: (item["created_at"], item["name"]),
            reverse=True,
        )

    def restore(self, source: Path, *, confirmed_by_user: bool) -> dict[str, str]:
        if not confirmed_by_user:
            raise PlanListError(
                "restore.confirmation_required",
                "恢复会覆盖当前账本；必须取得用户明确确认",
                status=409,
            )
        source = Path(source).expanduser().resolve()
        if not source.is_file():
            raise PlanListError("restore.source_missing", "备份文件不存在", status=404)
        if self.path.exists() and source == self.path.resolve():
            raise PlanListError("restore.same_file", "不能用当前数据库恢复自身")
        source_version = self._schema_version_at(source)
        if source_version != SCHEMA_VERSION:
            raise PlanListError(
                "database.schema_unsupported",
                "备份数据库不是当前 schema；拒绝恢复",
                status=409,
            )
        check = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        try:
            result = check.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise PlanListError(
                    "restore.integrity_failed",
                    "备份数据库完整性检查失败",
                    status=409,
                )
        finally:
            check.close()
        safety = self.backup() if self.path.is_file() else None
        self.root.mkdir(parents=True, exist_ok=True)
        source_conn = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        target_conn = sqlite3.connect(self.path)
        try:
            source_conn.backup(target_conn)
        finally:
            source_conn.close()
            target_conn.close()
        self.initialize()
        return {
            "restored_from": str(source),
            "safety_backup": str(safety) if safety else "",
        }

    def integrity_check(self) -> str:
        with self.connection(readonly=True) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])

    @staticmethod
    def _schema_version_at(path: Path) -> int:
        try:
            conn = sqlite3.connect(
                f"file:{path.as_posix()}?mode=ro",
                uri=True,
                timeout=5.0,
            )
            try:
                row = conn.execute(
                    "SELECT value FROM schema_meta WHERE key='schema_version'"
                ).fetchone()
                return int(row[0]) if row else 0
            finally:
                conn.close()
        except sqlite3.Error:
            return 0

    def _schema_version(self, conn: sqlite3.Connection) -> int:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='schema_meta'"
        ).fetchone()
        if not table:
            return 0
        value = self._meta_value(conn, "schema_version")
        return int(value or 0)

    def _meta_value(self, conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key=?",
            (key,),
        ).fetchone()
        return str(row["value"]) if row else None

    def _upsert_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            """
            INSERT INTO schema_meta(key, value) VALUES(?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (key, value),
        )
