"""Transactional write model for PlanList spaces, topics, and entries."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .db import Database
from .extractor import (
    Extractor,
    entry_to_dict,
    relation_to_dict,
    section_focus_to_dict,
    section_to_dict,
    space_to_dict,
    stage_to_dict,
    topic_to_dict,
)
from .forking import clone_state, relation_key, state_at_revision
from .models import (
    CONTENT_SCHEMA_VERSION,
    ENTRY_BASE_MUTABLE_FIELDS,
    IMMUTABLE_ENTRY_FIELDS,
    SECTION_CODE_BY_ROLE,
    SECTION_ROLES,
    PlanListError,
    derive_generated_codes,
    entry_ref,
    new_public_id,
    now_iso,
    parse_resource_ref,
    reject_unknown_fields,
    validate_agent_namespace,
    validate_entry_content,
    validate_entry_status,
    validate_entry_title,
    validate_section_data,
)
from .queries import resource_ref_exists


class PlanListService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.initialize()
        self.extractor = Extractor(database)

    def set_focus(self, data: dict[str, Any]) -> dict[str, Any]:
        request_id = data["request_id"]

        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, request_id)
            if existing is not None:
                return existing, None, True
            if data["space_id"] is None:
                focus = None
                revision = 0
            else:
                space = self._space(conn, data["space_id"], allow_archived=True)
                stage = None
                if data["stage_id"]:
                    stage = self._stage(conn, space["id"], data["stage_id"])
                else:
                    stage = self._active_stage(conn, space["id"], required=False)
                focus = {
                    "space_id": space["public_id"],
                    "stage_id": stage["public_id"] if stage else None,
                    "updated_at": now_iso(),
                }
                revision = space["head_revision"]
            conn.execute(
                """
                INSERT INTO workspace_state(key, value_json, updated_at)
                VALUES('focus', ?, ?)
                ON CONFLICT(key) DO UPDATE
                SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (json.dumps(focus, ensure_ascii=False), now_iso()),
            )
            result = {"revision": revision, "data": {"focus": focus}}
            self._store_receipt(conn, request_id, None, "focus.set", result)
            return result, None, False

        return self._write(request_id, "focus.set", operation)

    def set_current_focus(
        self,
        space_public_id: str,
        topic_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            self._require_topic_active(topic)
            section = self._section(conn, topic["id"], "C_STATE")

            target_id = None
            if data["entry_id"] is not None:
                target = self._entry(conn, space["id"], data["entry_id"])
                if target["archived_at"] is not None:
                    raise PlanListError(
                        "focus.entry_archived",
                        "当前焦点不能指向已归档 Entry",
                        status=409,
                    )
                if int(target["topic_id"]) != int(topic["id"]):
                    raise PlanListError(
                        "focus.topic_mismatch",
                        "当前焦点必须指向同一 Topic 的 Entry",
                        status=409,
                    )
                if target["section_role"] not in {"G_TOPIC", "P_PROGRESS"}:
                    raise PlanListError(
                        "focus.section_invalid",
                        "当前焦点只允许指向 G/P 中的 task、argument 或 test",
                        status=409,
                    )
                if target["entry_type"] not in {"task", "argument", "test"}:
                    raise PlanListError(
                        "focus.entry_type_invalid",
                        "当前焦点只允许 task、argument 或 test",
                        status=409,
                    )
                target_id = int(target["id"])

            if section["focus_entry_id"] == target_id:
                result = {
                    "revision": space["head_revision"],
                    "data": {
                        "topic_id": topic["public_id"],
                        "focus": self._current_focus_payload(conn, topic["id"]),
                        "changed": False,
                    },
                }
                self._store_receipt(
                    conn,
                    data["request_id"],
                    space["id"],
                    "topic.current_focus",
                    result,
                )
                return result, space["id"], False

            before = self._topic_event_state(conn, topic["id"])
            revision = self._next_revision(conn, space["id"])
            conn.execute(
                "UPDATE topic_section SET focus_entry_id=? WHERE id=?",
                (target_id, section["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "topic",
                topic["public_id"],
                "focus",
                before,
                self._topic_event_state(conn, topic["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {
                    "topic_id": topic["public_id"],
                    "focus": self._current_focus_payload(conn, topic["id"]),
                    "changed": True,
                },
            }
            self._store_receipt(
                conn,
                data["request_id"],
                space["id"],
                "topic.current_focus",
                result,
            )
            return result, space["id"], False

        return self._write(
            data["request_id"],
            "topic.current_focus",
            operation,
        )

    def create_space(self, data: dict[str, Any]) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            self._ensure_key_available(
                conn,
                "SELECT 1 FROM plan_space WHERE key=?",
                (data["key"],),
                "space.key_conflict",
            )
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO plan_space(
                    public_id, key, name, status, head_revision, created_at, updated_at
                ) VALUES(?, ?, ?, 'active', 1, ?, ?)
                """,
                (new_public_id("space"), data["key"], data["name"], now, now),
            )
            space_id = int(cur.lastrowid)
            stage = self._insert_stage(
                conn,
                space_id=space_id,
                sequence=1,
                name=data["stage_name"],
                key=data["stage_key"],
                opened_revision=1,
                created_at=now,
            )
            self._event(
                conn,
                space_id,
                1,
                "space",
                self._space(conn, str(space_id), by_internal=True)["public_id"],
                "create",
                None,
                {"name": data["name"], "status": "active"},
                data["request_id"],
            )
            self._event(
                conn,
                space_id,
                1,
                "stage",
                stage["public_id"],
                "create",
                None,
                stage_to_dict(stage, space_key=data["key"]),
                data["request_id"],
            )
            focus_row = conn.execute(
                "SELECT 1 FROM workspace_state WHERE key='focus'"
            ).fetchone()
            if focus_row is None:
                focus = {
                    "space_id": self._space(conn, str(space_id), by_internal=True)[
                        "public_id"
                    ],
                    "stage_id": stage["public_id"],
                    "updated_at": now,
                }
                conn.execute(
                    """
                    INSERT INTO workspace_state(key, value_json, updated_at)
                    VALUES('focus', ?, ?)
                    """,
                    (json.dumps(focus, ensure_ascii=False), now),
                )
            result = {
                "revision": 1,
                "data": {
                    "space": space_to_dict(
                        self._space(conn, str(space_id), by_internal=True)
                    ),
                    "stage": stage_to_dict(stage, space_key=data["key"]),
                },
            }
            self._store_receipt(
                conn, data["request_id"], space_id, "space.create", result
            )
            return result, space_id, False

        return self._write(data["request_id"], "space.create", operation)

    def fork_space(self, source_public_id: str, data: dict[str, Any]) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            self._ensure_key_available(
                conn,
                "SELECT 1 FROM plan_space WHERE key=?",
                (data["key"],),
                "space.key_conflict",
            )
            source = self._space(conn, source_public_id, allow_archived=True)
            revision = (
                source["head_revision"]
                if data.get("revision") is None
                else int(data["revision"])
            )
            if revision < 0 or revision > source["head_revision"]:
                raise PlanListError(
                    "space.revision_invalid",
                    f"fork revision 必须在 0..{source['head_revision']}",
                    status=409,
                )
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO plan_space(
                    public_id, key, name, status, head_revision,
                    forked_from_space_id, forked_from_revision,
                    created_at, updated_at
                ) VALUES(?, ?, ?, 'active', 1, ?, ?, ?, ?)
                """,
                (
                    new_public_id("space"),
                    data["key"],
                    data["name"],
                    source["id"],
                    revision,
                    now,
                    now,
                ),
            )
            target_id = int(cur.lastrowid)
            stage = self._insert_stage(
                conn,
                space_id=target_id,
                sequence=1,
                name="Working",
                key=data["stage_key"],
                opened_revision=1,
                created_at=now,
            )
            counts = clone_state(
                conn,
                target_space_id=target_id,
                revision=1,
                state=state_at_revision(conn, source["id"], revision),
            )
            for row in self._all_topic_rows(conn, target_id):
                self._event(
                    conn,
                    target_id,
                    1,
                    "topic",
                    row["public_id"],
                    "create",
                    None,
                    self._topic_event_state(conn, row["id"]),
                    data["request_id"],
                )
            for row in self._all_entry_rows(conn, target_id):
                self._event(
                    conn,
                    target_id,
                    1,
                    "entry",
                    row["public_id"],
                    "create",
                    None,
                    self._entry_event_state(conn, row["id"]),
                    data["request_id"],
                )
            for row in self._all_relation_rows(conn, target_id):
                self._event(
                    conn,
                    target_id,
                    1,
                    "relation",
                    row["public_id"],
                    "create",
                    None,
                    relation_to_dict(row),
                    data["request_id"],
                )
            target = self._space(conn, str(target_id), by_internal=True)
            result = {
                "revision": 1,
                "data": {
                    "space": space_to_dict(
                        target, fork_public_id=source["public_id"]
                    ),
                    "stage": stage_to_dict(stage, space_key=data["key"]),
                    "fork": {
                        "source_space_id": source["public_id"],
                        "source_revision": revision,
                        **counts,
                    },
                },
            }
            self._store_receipt(
                conn, data["request_id"], target_id, "space.fork", result
            )
            return result, target_id, False

        return self._write(data["request_id"], "space.fork", operation)

    def archive_space(
        self, space_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._assert_expected(space, data.get("expected_revision"))
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                """
                UPDATE plan_space
                SET status='archived', archived_at=?, updated_at=?
                WHERE id=?
                """,
                (now, now, space["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "space",
                space["public_id"],
                "archive",
                {"status": "active"},
                {"status": "archived", "archived_at": now},
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"space_id": space["public_id"], "status": "archived"},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "space.archive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "space.archive", operation)

    def unarchive_space(
        self, space_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id, allow_archived=True)
            if space["status"] != "archived":
                raise PlanListError(
                    "space.not_archived",
                    "Plan Space 未归档",
                    status=409,
                )
            self._assert_expected(space, data.get("expected_revision"))
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                """
                UPDATE plan_space
                SET status='active', archived_at=NULL, updated_at=?
                WHERE id=?
                """,
                (now, space["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "space",
                space["public_id"],
                "unarchive",
                {
                    "status": "archived",
                    "archived_at": space["archived_at"],
                },
                {"status": "active", "archived_at": None},
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"space_id": space["public_id"], "status": "active"},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "space.unarchive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "space.unarchive", operation)

    def create_stage(self, space_public_id: str, data: dict[str, Any]) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            if self._active_stage(conn, space["id"], required=False):
                raise PlanListError(
                    "stage.active_exists", "已有 active Stage，必须先 seal", status=409
                )
            revision = self._next_revision(conn, space["id"])
            sequence = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0)+1 FROM stage WHERE space_id=?",
                (space["id"],),
            ).fetchone()[0]
            stage = self._insert_stage(
                conn,
                space_id=space["id"],
                sequence=sequence,
                name=data["name"],
                key=data["key"],
                opened_revision=revision,
                created_at=now_iso(),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "stage",
                stage["public_id"],
                "create",
                None,
                stage_to_dict(stage, space_key=space["key"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"stage": stage_to_dict(stage, space_key=space["key"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "stage.create", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "stage.create", operation)

    def create_topic(self, space_public_id: str, data: dict[str, Any]) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            sort_key = self._next_topic_sort_key(conn, space["id"])
            self._ensure_key_available(
                conn,
                "SELECT 1 FROM topic WHERE space_id=? AND key=?",
                (space["id"], data["key"]),
                "topic.key_conflict",
            )
            cur = conn.execute(
                """
                INSERT INTO topic(
                    public_id, space_id, key, title, status, sort_key,
                    created_revision, updated_revision, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_public_id("topic"),
                    space["id"],
                    data["key"],
                    data["title"],
                    data["status"],
                    sort_key,
                    revision,
                    revision,
                    now,
                    now,
                ),
            )
            topic_id = int(cur.lastrowid)
            for role in SECTION_ROLES:
                conn.execute(
                    """
                    INSERT INTO topic_section(public_id, topic_id, role, created_at)
                    VALUES(?, ?, ?, ?)
                    """,
                    (new_public_id("sec"), topic_id, role, now),
                )
            topic = self._topic(conn, space["id"], str(topic_id), by_internal=True)
            self._event(
                conn,
                space["id"],
                revision,
                "topic",
                topic["public_id"],
                "create",
                None,
                self._topic_event_state(conn, topic_id),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"topic": self._topic_payload(conn, topic_id)},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "topic.create", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "topic.create", operation)

    def update_topic(
        self, space_public_id: str, topic_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            self._require_topic_active(topic)
            before = self._topic_event_state(conn, topic["id"])
            revision = self._next_revision(conn, space["id"])
            assignments = []
            values: list[Any] = []
            for key in ("title", "status"):
                if key in data:
                    assignments.append(f"{key}=?")
                    values.append(data[key])
            assignments.extend(["updated_revision=?", "updated_at=?"])
            values.extend([revision, now_iso(), topic["id"]])
            conn.execute(
                f"UPDATE topic SET {', '.join(assignments)} WHERE id=?", values
            )
            updated = self._topic(conn, space["id"], topic_public_id)
            self._event(
                conn,
                space["id"],
                revision,
                "topic",
                topic_public_id,
                "update",
                before,
                self._topic_event_state(conn, updated["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"topic": self._topic_payload(conn, updated["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "topic.update", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "topic.update", operation)

    def archive_topic(
        self, space_public_id: str, topic_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            self._require_topic_active(topic)
            before = self._topic_event_state(conn, topic["id"])
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                """
                UPDATE topic
                SET archived_at=?, updated_revision=?, updated_at=?
                WHERE id=?
                """,
                (now, revision, now, topic["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "topic",
                topic_public_id,
                "archive",
                before,
                self._topic_event_state(conn, topic["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"topic_id": topic_public_id, "archived_at": now},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "topic.archive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "topic.archive", operation)

    def unarchive_topic(
        self, space_public_id: str, topic_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            if topic["archived_at"] is None:
                raise PlanListError(
                    "topic.not_archived",
                    "Topic 未归档",
                    status=409,
                )
            before = self._topic_event_state(conn, topic["id"])
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                """
                UPDATE topic
                SET archived_at=NULL, updated_revision=?, updated_at=?
                WHERE id=?
                """,
                (revision, now, topic["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "topic",
                topic_public_id,
                "unarchive",
                before,
                self._topic_event_state(conn, topic["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"topic_id": topic_public_id, "archived_at": None},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "topic.unarchive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "topic.unarchive", operation)

    def create_entry(
        self,
        space_public_id: str,
        topic_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            self._require_topic_active(topic)
            section = self._section(conn, topic["id"], data["section_role"])
            parent_id = self._resolve_parent(
                conn, section["id"], data.get("parent_id")
            )
            self._validate_entry_placement(
                conn,
                data["section_role"],
                data["entry_type"],
                parent_id,
            )
            self._validate_related_refs(conn, data["content"]["related_refs"])
            revision = self._next_revision(conn, space["id"])
            row = self._insert_entry(
                conn,
                section_id=section["id"],
                parent_id=parent_id,
                revision=revision,
                data=data,
            )
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                row["public_id"],
                "create",
                None,
                self._entry_event_state(conn, row["id"]),
                data["request_id"],
            )
            payload = self._entry_payload(conn, row["id"])
            self._store_receipt(
                conn,
                data["request_id"],
                space["id"],
                "entry.create",
                {"revision": revision, "data": {"entry": payload}},
            )
            return (
                {
                    "revision": revision,
                    "data": {"entry": payload},
                },
                space["id"],
                False,
            )

        return self._write(data["request_id"], "entry.create", operation)

    def create_entries(
        self,
        space_public_id: str,
        topic_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            topic = self._topic(conn, space["id"], topic_public_id)
            self._require_topic_active(topic)
            revision = self._next_revision(conn, space["id"])
            rows = []
            for item in data["entries"]:
                section = self._section(conn, topic["id"], item["section_role"])
                parent_id = self._resolve_parent(
                    conn, section["id"], item.get("parent_id")
                )
                self._validate_entry_placement(
                    conn,
                    item["section_role"],
                    item["entry_type"],
                    parent_id,
                )
                self._validate_related_refs(
                    conn,
                    item["content"]["related_refs"],
                )
                rows.append(
                    self._insert_entry(
                        conn,
                        section_id=section["id"],
                        parent_id=parent_id,
                        revision=revision,
                        data=item,
                    )
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "entry",
                    rows[-1]["public_id"],
                    "create",
                    None,
                    self._entry_event_state(conn, rows[-1]["id"]),
                    data["request_id"],
                )
            payload = [self._entry_payload(conn, row["id"]) for row in rows]
            result = {
                "revision": revision,
                "data": {"entries": payload},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.batch", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.batch", operation)

    def update_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            reject_unknown_fields(
                data,
                ENTRY_BASE_MUTABLE_FIELDS,
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            if "status" in data:
                data["status"] = validate_entry_status(
                    data["status"],
                    entry["entry_type"],
                )
            content = json.loads(entry["content_json"])
            if "text" in data:
                content["text"] = data["text"]
            if "source_refs" in data:
                content["source_refs"] = data["source_refs"]
            if "related_refs" in data:
                content["related_refs"] = data["related_refs"]
            validated_content = validate_entry_content(
                entry["section_role"],
                content,
                entry["entry_type"],
            )
            if "title" in data:
                data["title"] = validate_entry_title(
                    entry["section_role"],
                    data["title"],
                )
            self._validate_related_refs(
                conn,
                validated_content["related_refs"],
            )
            core_content = {
                "text": validated_content["text"],
                "data": validated_content["data"],
                "source_refs": validated_content["source_refs"],
                "related_refs": validated_content["related_refs"],
            }
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            assignments = []
            values: list[Any] = []
            direct = {}
            for key in ("status", "title"):
                if key in data:
                    direct[key] = data[key]
            if "text" in data or "source_refs" in data or "related_refs" in data:
                direct["content_json"] = json.dumps(
                    core_content, ensure_ascii=False, sort_keys=True
                )
            for key, value in direct.items():
                assignments.append(f"{key}=?")
                values.append(value)
            assignments.extend(["updated_revision=?", "updated_at=?"])
            values.extend([revision, now_iso(), entry["id"]])
            conn.execute(
                f"UPDATE entry SET {', '.join(assignments)} WHERE id=?", values
            )
            updated = self._entry(conn, space["id"], entry_public_id)
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "update",
                before,
                self._entry_event_state(conn, updated["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, updated["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.update", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.update", operation)

    def move_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            reject_unknown_fields(
                data,
                {"request_id", "expected_revision", "parent_id", "sort_key"},
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            parent_id = self._resolve_parent(
                conn, entry["section_id"], data.get("parent_id")
            )
            self._validate_entry_placement(
                conn,
                entry["section_role"],
                entry["entry_type"],
                parent_id,
            )
            if entry["section_role"] in {"G_TOPIC", "P_PROGRESS"} and data.get(
                "sort_key"
            ) is not None:
                raise PlanListError(
                    "entry.sort_generated",
                    f"{entry['section_role']} 的生成编号和排序由后端维护，不接受 sort_key",
                )
            if parent_id is not None:
                descendant_ids = self._descendant_ids(conn, entry["id"])
                if parent_id in descendant_ids:
                    raise PlanListError(
                        "entry.parent_cycle", "不能把条目移动到自身子树", status=409
                    )
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            sort_key = data.get("sort_key") or self._next_entry_sort_key(
                conn, entry["section_id"], parent_id
            )
            conn.execute(
                """
                UPDATE entry
                SET parent_id=?, sort_key=?,
                    updated_revision=?, updated_at=?
                WHERE id=?
                """,
                (
                    parent_id,
                    sort_key,
                    revision,
                    now_iso(),
                    entry["id"],
                ),
            )
            updated = self._entry(conn, space["id"], entry_public_id)
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "move",
                before,
                self._entry_event_state(conn, updated["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, updated["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.move", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.move", operation)

    def reorder_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            siblings = conn.execute(
                """
                SELECT * FROM entry
                WHERE section_id=? AND parent_id IS ? AND archived_at IS NULL
                ORDER BY sort_key, public_id
                """,
                (entry["section_id"], entry["parent_id"]),
            ).fetchall()
            others = [row for row in siblings if int(row["id"]) != int(entry["id"])]
            anchor_id = data.get("before_id") or data.get("after_id")
            anchor = None
            if anchor_id:
                anchor = next(
                    (row for row in others if row["public_id"] == anchor_id), None
                )
                if anchor is None:
                    raise PlanListError(
                        "entry.reorder_invalid", "排序锚点必须是同父级条目", status=409
                    )
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            if data.get("before_id"):
                index = others.index(anchor)
            elif data.get("after_id"):
                index = others.index(anchor) + 1
            else:
                index = len(others)
            ordered = [*others[:index], entry, *others[index:]]
            changed: list[sqlite3.Row] = []
            for position, row in enumerate(ordered, start=1):
                key = f"{position * 10:020d}"
                if str(row["sort_key"]) == key:
                    continue
                conn.execute(
                    """
                    UPDATE entry
                    SET sort_key=?, updated_revision=?, updated_at=?
                    WHERE id=?
                    """,
                    (key, revision, now_iso(), row["id"]),
                )
                changed.append(row)
            for row in changed:
                current = self._entry(conn, space["id"], row["public_id"])
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "entry",
                    row["public_id"],
                    "reorder",
                    before if int(row["id"]) == int(entry["id"]) else None,
                    self._entry_event_state(conn, current["id"]),
                    data["request_id"],
                )
            updated = self._entry(conn, space["id"], entry_public_id)
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, updated["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.reorder", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.reorder", operation)

    def archive_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            child_count = conn.execute(
                "SELECT COUNT(*) FROM entry WHERE parent_id=? AND archived_at IS NULL",
                (entry["id"],),
            ).fetchone()[0]
            if child_count and not data["recursive"]:
                raise PlanListError(
                    "entry.has_children", "Entry 有子项，需要 recursive=true", status=409
                )
            ids = (
                self._descendant_ids(conn, entry["id"])
                if data["recursive"]
                else {int(entry["id"])}
            )
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            changed = []
            for internal_id in sorted(ids):
                row = self._entry_by_id(conn, space["id"], internal_id)
                before = self._entry_event_state(conn, internal_id)
                conn.execute(
                    """
                    UPDATE entry
                    SET archived_at=?, updated_revision=?, updated_at=?
                    WHERE id=?
                    """,
                    (now, revision, now, internal_id),
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "entry",
                    row["public_id"],
                    "archive",
                    before,
                    self._entry_event_state(conn, internal_id),
                    data["request_id"],
                )
                changed.append(row["public_id"])

            focus_topics = conn.execute(
                """
                SELECT ts.id AS section_id, ts.topic_id, t.public_id AS topic_public_id
                FROM topic_section ts
                JOIN topic t ON t.id=ts.topic_id
                WHERE ts.role='C_STATE'
                  AND ts.focus_entry_id IN (
                      SELECT value FROM json_each(?)
                  )
                """,
                (json.dumps(sorted(ids)),),
            ).fetchall()
            for focus_topic in focus_topics:
                before_topic = self._topic_event_state(
                    conn, int(focus_topic["topic_id"])
                )
                conn.execute(
                    "UPDATE topic_section SET focus_entry_id=NULL WHERE id=?",
                    (focus_topic["section_id"],),
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "topic",
                    focus_topic["topic_public_id"],
                    "focus",
                    before_topic,
                    self._topic_event_state(
                        conn, int(focus_topic["topic_id"])
                    ),
                    data["request_id"],
                )
            result = {
                "revision": revision,
                "data": {
                    "entry_id": entry_public_id,
                    "archived_ids": changed,
                    "archived_count": len(changed),
                },
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.archive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.archive", operation)

    def unarchive_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            if entry["topic_archived_at"] is not None:
                raise PlanListError(
                    "topic.archived",
                    "Entry 所属 Topic 已归档",
                    status=409,
                )
            if entry["archived_at"] is None:
                raise PlanListError(
                    "entry.not_archived",
                    "Entry 未归档",
                    status=409,
                )
            parent_id = entry["parent_id"]
            while parent_id is not None:
                parent = conn.execute(
                    "SELECT parent_id, archived_at FROM entry WHERE id=?",
                    (parent_id,),
                ).fetchone()
                if parent is None:
                    break
                if parent["archived_at"] is not None:
                    raise PlanListError(
                        "entry.parent_archived",
                        "Entry 的祖先已归档",
                        status=409,
                    )
                parent_id = parent["parent_id"]

            candidate_ids = (
                self._descendant_ids(conn, entry["id"])
                if data["recursive"]
                else {int(entry["id"])}
            )
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            changed = []
            for internal_id in sorted(candidate_ids):
                row = self._entry_by_id(conn, space["id"], internal_id)
                if row["archived_at"] is None:
                    continue
                before = self._entry_event_state(conn, internal_id)
                conn.execute(
                    """
                    UPDATE entry
                    SET archived_at=NULL, updated_revision=?, updated_at=?
                    WHERE id=?
                    """,
                    (revision, now, internal_id),
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "entry",
                    row["public_id"],
                    "unarchive",
                    before,
                    self._entry_event_state(conn, internal_id),
                    data["request_id"],
                )
                changed.append(row["public_id"])
            result = {
                "revision": revision,
                "data": {
                    "entry_id": entry_public_id,
                    "unarchived_ids": changed,
                    "unarchived_count": len(changed),
                    "recursive": data["recursive"],
                },
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.unarchive", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.unarchive", operation)

    def delete_entry(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            child_count = conn.execute(
                "SELECT COUNT(*) FROM entry WHERE parent_id=?",
                (entry["id"],),
            ).fetchone()[0]
            if child_count and not data["recursive"]:
                raise PlanListError(
                    "entry.has_children",
                    "Entry 有子项，需要 recursive=true",
                    status=409,
                )
            ids = (
                self._descendant_ids(conn, int(entry["id"]))
                if data["recursive"]
                else {int(entry["id"])}
            )
            rows = [
                self._entry_by_id(conn, space["id"], internal_id)
                for internal_id in sorted(ids)
            ]
            public_ids = [str(row["public_id"]) for row in rows]
            deleted_refs = {
                entry_ref(
                    str(row["space_key"]),
                    str(row["topic_key"]),
                    str(row["section_role"]),
                    str(row["key"]),
                )
                for row in rows
            }
            revision = self._next_revision(conn, space["id"])
            now = now_iso()

            focus_topics = conn.execute(
                """
                SELECT ts.id AS section_id, ts.topic_id,
                       t.public_id AS topic_public_id
                FROM topic_section ts
                JOIN topic t ON t.id=ts.topic_id
                WHERE ts.role='C_STATE'
                  AND ts.focus_entry_id IN (
                      SELECT value FROM json_each(?)
                  )
                """,
                (json.dumps(sorted(ids)),),
            ).fetchall()
            for focus_topic in focus_topics:
                before_topic = self._topic_event_state(
                    conn, int(focus_topic["topic_id"])
                )
                conn.execute(
                    "UPDATE topic_section SET focus_entry_id=NULL WHERE id=?",
                    (focus_topic["section_id"],),
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "topic",
                    focus_topic["topic_public_id"],
                    "focus",
                    before_topic,
                    self._topic_event_state(
                        conn, int(focus_topic["topic_id"])
                    ),
                    data["request_id"],
                )

            relation_rows = conn.execute(
                """
                SELECT r.*, f.public_id AS from_public_id,
                       t.public_id AS to_public_id
                FROM entry_relation r
                JOIN entry f ON f.id=r.from_entry_id
                JOIN entry t ON t.id=r.to_entry_id
                WHERE r.from_entry_id IN (
                          SELECT value FROM json_each(?)
                      )
                   OR r.to_entry_id IN (
                          SELECT value FROM json_each(?)
                      )
                """,
                (
                    json.dumps(sorted(ids)),
                    json.dumps(sorted(ids)),
                ),
            ).fetchall()

            external_rows = conn.execute(
                """
                SELECT e.*, ts.role AS section_role, ts.topic_id AS topic_id,
                       t.public_id AS topic_public_id,
                       t.archived_at AS topic_archived_at,
                       t.key AS topic_key, s.key AS space_key,
                       p.public_id AS parent_public_id, p.key AS parent_key,
                       o.public_id AS origin_entry_public_id
                FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                JOIN topic t ON t.id=ts.topic_id
                JOIN plan_space s ON s.id=t.space_id
                LEFT JOIN entry p ON p.id=e.parent_id
                LEFT JOIN entry o ON o.id=e.origin_entry_id
                WHERE t.space_id=?
                  AND e.id NOT IN (
                      SELECT value FROM json_each(?)
                  )
                ORDER BY e.id
                """,
                (space["id"], json.dumps(sorted(ids))),
            ).fetchall()
            cleaned_related_count = 0
            cleared_origin_count = 0
            for external in external_rows:
                before = self._entry_event_state(conn, int(external["id"]))
                content = json.loads(external["content_json"])
                related = list(content.get("related_refs") or [])
                filtered = [ref for ref in related if ref not in deleted_refs]
                related_changed = filtered != related
                origin_changed = int(external["origin_entry_id"] or 0) in ids
                if not related_changed and not origin_changed:
                    continue
                if related_changed:
                    content["related_refs"] = filtered
                    cleaned_related_count += len(related) - len(filtered)
                if origin_changed:
                    cleared_origin_count += 1
                conn.execute(
                    """
                    UPDATE entry
                    SET content_json=?, origin_entry_id=?,
                        updated_revision=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        json.dumps(content, ensure_ascii=False, sort_keys=True),
                        None if origin_changed else external["origin_entry_id"],
                        revision,
                        now,
                        external["id"],
                    ),
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "entry",
                    external["public_id"],
                    "hard_delete_cleanup",
                    before,
                    self._entry_event_state(conn, int(external["id"])),
                    data["request_id"],
                )

            conn.execute(
                """
                DELETE FROM change_event
                WHERE entity_type='entry'
                  AND entity_id IN (
                      SELECT value FROM json_each(?)
                  )
                """,
                (json.dumps(sorted(public_ids)),),
            )
            relation_public_ids = [
                str(row["public_id"]) for row in relation_rows
            ]
            if relation_public_ids:
                conn.execute(
                    """
                    DELETE FROM change_event
                    WHERE entity_type='relation'
                      AND entity_id IN (
                          SELECT value FROM json_each(?)
                      )
                    """,
                    (json.dumps(sorted(relation_public_ids)),),
                )

            for public_id in sorted(public_ids):
                conn.execute(
                    """
                    DELETE FROM request_receipt
                    WHERE instr(response_json, ?) > 0
                    """,
                    (public_id,),
                )

            conn.execute("DELETE FROM entry WHERE id=?", (entry["id"],))
            self._event(
                conn,
                space["id"],
                revision,
                "entry_tree",
                entry_public_id,
                "hard_delete",
                None,
                None,
                data["request_id"],
            )
            self._validate_structure(conn, space["id"])
            result = {
                "revision": revision,
                "data": {
                    "entry_id": entry_public_id,
                    "deleted_ids": sorted(public_ids),
                    "deleted_count": len(public_ids),
                    "deleted_relation_count": len(relation_rows),
                    "cleaned_related_ref_count": cleaned_related_count,
                    "cleared_origin_count": cleared_origin_count,
                    "cleared_focus_topic_ids": sorted(
                        str(row["topic_public_id"]) for row in focus_topics
                    ),
                },
            }
            self._store_receipt(
                conn,
                data["request_id"],
                space["id"],
                "entry.hard_delete",
                result,
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.hard_delete", operation)

    def add_relation(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            source = self._entry(conn, space["id"], entry_public_id)
            target = (
                self._entry_by_ref(conn, space, data["to_ref"])
                if data.get("to_ref")
                else self._entry(conn, space["id"], data["to_entry_id"])
            )
            self._require_entry_writable(conn, source)
            self._require_entry_writable(conn, target)
            if int(source["id"]) == int(target["id"]):
                raise PlanListError(
                    "relation.self", "不能创建指向自身的 relation", status=409
                )
            revision = self._next_revision(conn, space["id"])
            try:
                cur = conn.execute(
                    """
                    INSERT INTO entry_relation(
                        public_id, from_entry_id, to_entry_id, relation_type, created_at
                    ) VALUES(?, ?, ?, ?, ?)
                    """,
                    (
                        new_public_id("rel"),
                        source["id"],
                        target["id"],
                        data["relation_type"],
                        now_iso(),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise PlanListError(
                    "relation.duplicate", "相同关系已存在", status=409
                ) from error
            row = self._relation_by_id(conn, int(cur.lastrowid))
            payload = relation_to_dict(row)
            self._event(
                conn,
                space["id"],
                revision,
                "relation",
                row["public_id"],
                "create",
                None,
                payload,
                data["request_id"],
            )
            result = {"revision": revision, "data": {"relation": payload}}
            self._store_receipt(
                conn, data["request_id"], space["id"], "relation.create", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "relation.create", operation)

    def remove_relation(
        self,
        space_public_id: str,
        entry_public_id: str,
        relation_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            row = self._relation_by_id_or_public(conn, relation_public_id)
            if int(entry["id"]) not in (
                int(row["from_entry_id"]),
                int(row["to_entry_id"]),
            ):
                raise PlanListError("relation.not_found", "关系不存在", status=404)
            before = relation_to_dict(row)
            revision = self._next_revision(conn, space["id"])
            conn.execute("DELETE FROM entry_relation WHERE id=?", (row["id"],))
            self._event(
                conn,
                space["id"],
                revision,
                "relation",
                relation_public_id,
                "remove",
                before,
                None,
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"relation_id": relation_public_id, "removed": True},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "relation.remove", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "relation.remove", operation)

    def update_entry_data(
        self,
        space_public_id: str,
        entry_public_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            reject_unknown_fields(
                data,
                {"request_id", "expected_revision", "set"},
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            fields = validate_section_data(
                entry["section_role"],
                data["set"],
                partial=True,
                entry_type=entry["entry_type"],
            )
            content = json.loads(entry["content_json"])
            content["data"].update(fields)
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            conn.execute(
                """
                UPDATE entry
                SET content_json=?, content_schema_version=?,
                    updated_revision=?, updated_at=?
                WHERE id=?
                """,
                (
                    json.dumps(content, ensure_ascii=False, sort_keys=True),
                    CONTENT_SCHEMA_VERSION,
                    revision,
                    now_iso(),
                    entry["id"],
                ),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "update",
                before,
                self._entry_event_state(conn, entry["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, entry["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "entry.data.update", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "entry.data.update", operation)

    def put_extension(
        self,
        space_public_id: str,
        entry_public_id: str,
        namespace: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            valid_namespace = validate_agent_namespace(namespace)
            reject_unknown_fields(
                data,
                {
                    "request_id",
                    "expected_revision",
                    "schema_version",
                    "payload",
                },
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            self._upsert_extension(
                conn,
                entry_id=entry["id"],
                namespace=valid_namespace,
                schema_version=int(data["schema_version"]),
                payload=data["payload"],
                revision=revision,
                created_at=now,
            )
            conn.execute(
                """
                UPDATE entry SET updated_revision=?, updated_at=? WHERE id=?
                """,
                (revision, now, entry["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "update",
                before,
                self._entry_event_state(conn, entry["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, entry["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "extension.put", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "extension.put", operation)

    def patch_extension(
        self,
        space_public_id: str,
        entry_public_id: str,
        namespace: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            valid_namespace = validate_agent_namespace(namespace)
            reject_unknown_fields(
                data,
                {
                    "request_id",
                    "expected_revision",
                    "schema_version",
                    "set",
                    "remove",
                },
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            package = self._extension_row(conn, entry["id"], valid_namespace)
            payload = json.loads(package["payload_json"])
            for field in data["remove"]:
                payload.pop(field, None)
            payload.update(data["set"])
            schema_version = (
                int(data["schema_version"])
                if data.get("schema_version") is not None
                else int(package["schema_version"])
            )
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            self._upsert_extension(
                conn,
                entry_id=entry["id"],
                namespace=valid_namespace,
                schema_version=schema_version,
                payload=payload,
                revision=revision,
                created_at=now,
            )
            conn.execute(
                "UPDATE entry SET updated_revision=?, updated_at=? WHERE id=?",
                (revision, now, entry["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "update",
                before,
                self._entry_event_state(conn, entry["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, entry["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "extension.patch", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "extension.patch", operation)

    def delete_extension(
        self,
        space_public_id: str,
        entry_public_id: str,
        namespace: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        def operation(conn: sqlite3.Connection):
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            valid_namespace = validate_agent_namespace(namespace)
            reject_unknown_fields(
                data,
                {"request_id", "expected_revision"},
                immutable=IMMUTABLE_ENTRY_FIELDS,
            )
            space = self._space(conn, space_public_id)
            self._require_active_stage(conn, space["id"])
            self._assert_expected(space, data.get("expected_revision"))
            entry = self._entry(conn, space["id"], entry_public_id)
            self._require_entry_writable(conn, entry)
            self._extension_row(conn, entry["id"], valid_namespace)
            before = self._entry_event_state(conn, entry["id"])
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                "DELETE FROM entry_extension WHERE entry_id=? AND namespace=?",
                (entry["id"], valid_namespace),
            )
            conn.execute(
                "UPDATE entry SET updated_revision=?, updated_at=? WHERE id=?",
                (revision, now, entry["id"]),
            )
            self._event(
                conn,
                space["id"],
                revision,
                "entry",
                entry_public_id,
                "update",
                before,
                self._entry_event_state(conn, entry["id"]),
                data["request_id"],
            )
            result = {
                "revision": revision,
                "data": {"entry": self._entry_payload(conn, entry["id"])},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "extension.delete", result
            )
            return result, space["id"], False

        return self._write(data["request_id"], "extension.delete", operation)

    def seal_stage(
        self, space_public_id: str, stage_public_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        exported_path: Path | None = None

        def operation(conn: sqlite3.Connection):
            nonlocal exported_path
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id)
            stage = self._stage(conn, space["id"], stage_public_id)
            if stage["status"] != "active":
                raise PlanListError("stage.already_sealed", "Stage 已封存", status=409)
            self._assert_expected(space, data.get("expected_revision"))
            errors = self._validate_structure(conn, space["id"])
            if errors:
                raise PlanListError(
                    "extract.integrity_failed", "; ".join(errors), status=409
                )
            active_topics = conn.execute(
                """
                SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                       o.public_id AS origin_topic_public_id
                FROM topic AS t
                JOIN plan_space AS s ON s.id=t.space_id
                LEFT JOIN topic AS o ON o.id=t.origin_topic_id
                WHERE t.space_id=? AND t.archived_at IS NULL
                ORDER BY t.sort_key, t.public_id
                """,
                (space["id"],),
            ).fetchall()
            active_topic_public_ids = [str(row["public_id"]) for row in active_topics]
            topic_before = {
                int(row["id"]): self._topic_event_state(conn, int(row["id"]))
                for row in active_topics
            }
            revision = self._next_revision(conn, space["id"])
            now = now_iso()
            conn.execute(
                """
                UPDATE stage
                SET status='sealed', sealed_revision=?, sealed_at=?
                WHERE id=?
                """,
                (revision, now, stage["id"]),
            )
            sealed_stage = dict(stage)
            sealed_stage.update(
                {
                    "status": "sealed",
                    "sealed_revision": revision,
                    "sealed_at": now,
                    "sealed_snapshot_id": None,
                }
            )
            for topic in active_topics:
                conn.execute(
                    """
                    UPDATE topic
                    SET archived_at=?, updated_revision=?, updated_at=?
                    WHERE id=?
                    """,
                    (now, revision, now, topic["id"]),
                )
            refreshed_space = self._space(conn, space_public_id)
            result = self.extractor.export(
                conn,
                space_row=refreshed_space,
                revision=revision,
                scope_type="stage",
                filters={"include_archived": True},
                public_filters={"include_archived": True},
                stage_row=sealed_stage,
                format="jsonl",
                topic_public_ids=active_topic_public_ids,
            )
            exported_path = Path(result["path"])
            snapshot_id = self._insert_snapshot(
                conn,
                space_id=space["id"],
                stage_id=stage["id"],
                scope_type="stage",
                revision=revision,
                filters={"include_archived": True},
                format="jsonl",
                result=result,
            )
            conn.execute(
                "UPDATE stage SET sealed_snapshot_id=? WHERE id=?",
                (snapshot_id, stage["id"]),
            )
            sealed_stage_view = stage_to_dict(
                sealed_stage, space_key=space["key"]
            )
            sealed_stage_view["sealed_snapshot_id"] = result["id"]
            self._event(
                conn,
                space["id"],
                revision,
                "stage",
                stage["public_id"],
                "seal",
                stage_to_dict(stage, space_key=space["key"]),
                {
                    **sealed_stage_view,
                    "snapshot_id": result["id"],
                },
                data["request_id"],
            )
            sealed_topics: list[dict[str, Any]] = []
            for topic in active_topics:
                topic_internal_id = int(topic["id"])
                after_state = self._topic_event_state(conn, topic_internal_id)
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "topic",
                    str(topic["public_id"]),
                    "seal",
                    topic_before[topic_internal_id],
                    {
                        **after_state,
                        "sealed_by_stage_ref": sealed_stage_view["ref"],
                    },
                    data["request_id"],
                )
                sealed_topics.append(
                    topic_to_dict(
                        self._topic_with_refs_by_id(conn, topic_internal_id)
                    )
                )
            next_stage = None
            if data.get("create_next", True):
                next_stage = self._insert_stage(
                    conn,
                    space_id=space["id"],
                    sequence=stage["sequence"] + 1,
                    name=f"Stage {stage['sequence'] + 1}",
                    key=data.get("next_stage_key") or f"stage-{stage['sequence'] + 1}",
                    opened_revision=revision,
                    created_at=now,
                )
                self._event(
                    conn,
                    space["id"],
                    revision,
                    "stage",
                    next_stage["public_id"],
                    "create",
                    None,
                    stage_to_dict(next_stage, space_key=space["key"]),
                    data["request_id"],
                )
            focus_row = conn.execute(
                "SELECT value_json FROM workspace_state WHERE key='focus'"
            ).fetchone()
            if focus_row is not None:
                focus = json.loads(focus_row["value_json"])
                if (
                    focus.get("space_id") == space["public_id"]
                    and focus.get("stage_id") == stage["public_id"]
                ):
                    focus["stage_id"] = (
                        next_stage["public_id"] if next_stage is not None else None
                    )
                    focus["updated_at"] = now
                    conn.execute(
                        """
                        UPDATE workspace_state
                        SET value_json=?, updated_at=?
                        WHERE key='focus'
                        """,
                        (json.dumps(focus, ensure_ascii=False), now),
                    )
            payload = {
                "revision": revision,
                "data": {
                    "stage": {**sealed_stage_view, "snapshot_id": result["id"]},
                    "sealed_topics": sealed_topics,
                    "next_stage": (
                        stage_to_dict(next_stage, space_key=space["key"])
                        if next_stage
                        else None
                    ),
                    "snapshot": result,
                },
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "stage.seal", payload
            )
            return payload, space["id"], False

        try:
            return self._write(data["request_id"], "stage.seal", operation)
        except BaseException:
            if exported_path is not None:
                shutil.rmtree(exported_path, ignore_errors=True)
            raise

    def extract(self, space_public_id: str, data: dict[str, Any]) -> dict[str, Any]:
        exported_path: Path | None = None

        def operation(conn: sqlite3.Connection):
            nonlocal exported_path
            existing = self._receipt(conn, data["request_id"])
            if existing is not None:
                return existing, None, True
            space = self._space(conn, space_public_id, allow_archived=True)
            self._assert_expected(space, data.get("expected_revision"))
            stage = None
            if data["scope"] == "stage":
                if not data.get("stage_id"):
                    raise PlanListError("stage.not_found", "stage scope 需要 stage_id")
                stage = self._stage(conn, space["id"], data["stage_id"])
                if stage["status"] == "sealed" and stage["sealed_snapshot_id"]:
                    if data["filters"] or data["format"] != "jsonl":
                        raise PlanListError(
                            "extract.sealed_stage_snapshot_only",
                            "sealed Stage 已有不可变快照；请读取 manifest/JSONL 后筛选",
                            status=409,
                        )
                    row = conn.execute(
                        """
                        SELECT x.*, s.public_id AS space_public_id,
                               st.public_id AS stage_public_id
                        FROM snapshot AS x
                        JOIN plan_space AS s ON s.id=x.space_id
                        LEFT JOIN stage AS st ON st.id=x.stage_id
                        WHERE x.id=?
                        """,
                        (stage["sealed_snapshot_id"],),
                    ).fetchone()
                    payload = {
                        "revision": space["head_revision"],
                        "data": {
                            "snapshot": {
                                "id": row["public_id"],
                                "path": row["path"],
                                "content_sha256": row["content_sha256"],
                                "file_sha256": row["file_sha256"],
                                "topic_count": row["topic_count"],
                                "entry_count": row["entry_count"],
                                "relation_count": row["relation_count"],
                                "reused": True,
                            }
                        },
                    }
                    self._store_receipt(
                        conn, data["request_id"], space["id"], "extract.create", payload
                    )
                    return payload, space["id"], False
            result = self.extractor.export(
                conn,
                space_row=space,
                revision=space["head_revision"],
                scope_type=data["scope"],
                filters=data["filters"],
                public_filters=data["public_filters"],
                stage_row=stage,
                stage_public_id=(stage["public_id"] if stage else None),
                format=data["format"],
            )
            exported_path = Path(result["path"])
            self._insert_snapshot(
                conn,
                space_id=space["id"],
                stage_id=stage["id"] if stage else None,
                scope_type=data["scope"],
                revision=space["head_revision"],
                filters=data["public_filters"],
                format=data["format"],
                result=result,
            )
            payload = {
                "revision": space["head_revision"],
                "data": {"snapshot": {**result, "reused": False}},
            }
            self._store_receipt(
                conn, data["request_id"], space["id"], "extract.create", payload
            )
            return payload, space["id"], False

        try:
            return self._write(data["request_id"], "extract.create", operation)
        except BaseException:
            if exported_path is not None:
                shutil.rmtree(exported_path, ignore_errors=True)
            raise

    def _insert_entry(
        self,
        conn: sqlite3.Connection,
        *,
        section_id: int,
        parent_id: int | None,
        revision: int,
        data: dict[str, Any],
    ) -> sqlite3.Row:
        now = now_iso()
        self._ensure_key_available(
            conn,
            "SELECT 1 FROM entry WHERE section_id=? AND key=?",
            (section_id, data["key"]),
            "entry.key_conflict",
        )
        sort_key = data.get("sort_key") or self._next_entry_sort_key(
            conn, section_id, parent_id
        )
        content = data["content"]
        core_content = {
            "text": content["text"],
            "data": content["data"],
            "source_refs": content["source_refs"],
            "related_refs": content["related_refs"],
        }
        cur = conn.execute(
            """
            INSERT INTO entry(
                public_id, section_id, key, parent_id, entry_type, status, title,
                content_json, content_schema_version, sort_key,
                created_revision, updated_revision, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_public_id("entry"),
                section_id,
                data["key"],
                parent_id,
                data["entry_type"],
                data["status"],
                data["title"],
                json.dumps(core_content, ensure_ascii=False, sort_keys=True),
                CONTENT_SCHEMA_VERSION,
                sort_key,
                revision,
                revision,
                now,
                now,
            ),
        )
        entry_id = int(cur.lastrowid)
        for namespace, package in content.get("extensions", {}).items():
            self._upsert_extension(
                conn,
                entry_id=entry_id,
                namespace=namespace,
                schema_version=int(package["schema_version"]),
                payload=package["payload"],
                revision=revision,
                created_at=now,
            )
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                   t.key AS topic_key, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE e.id=?
            """,
            (cur.lastrowid,),
        ).fetchone()
        return row

    def _insert_stage(
        self,
        conn: sqlite3.Connection,
        *,
        space_id: int,
        sequence: int,
        name: str,
        key: str,
        opened_revision: int,
        created_at: str,
    ) -> sqlite3.Row:
        self._ensure_key_available(
            conn,
            "SELECT 1 FROM stage WHERE space_id=? AND key=?",
            (space_id, key),
            "stage.key_conflict",
        )
        cur = conn.execute(
            """
            INSERT INTO stage(
                public_id, space_id, key, sequence, name, status,
                opened_revision, created_at
            ) VALUES(?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                new_public_id("stage"),
                space_id,
                key,
                sequence,
                name,
                opened_revision,
                created_at,
            ),
        )
        return conn.execute("SELECT * FROM stage WHERE id=?", (cur.lastrowid,)).fetchone()

    def _resolve_parent(
        self,
        conn: sqlite3.Connection,
        section_id: int,
        public_id: str | None,
    ) -> int | None:
        if not public_id:
            return None
        row = conn.execute(
            """
            SELECT * FROM entry
            WHERE section_id=? AND public_id=?
            """,
            (section_id, public_id),
        ).fetchone()
        if row is None:
            raise PlanListError(
                "entry.parent_invalid", "父条目必须位于同一固定 Section", status=404
            )
        if row["archived_at"] is not None:
            raise PlanListError(
                "entry.parent_archived", "不能挂到已归档条目下", status=409
            )
        return int(row["id"])

    def _validate_entry_placement(
        self,
        conn: sqlite3.Connection,
        section_role: str,
        entry_type: str,
        parent_id: int | None,
    ) -> None:
        section = SECTION_CODE_BY_ROLE[section_role]
        if section_role == "C_STATE" and parent_id is not None:
            raise PlanListError(
                "entry.parent_not_allowed",
                "C 不允许建立父子层级",
            )
        if section_role not in {"G_TOPIC", "P_PROGRESS"}:
            return

        if parent_id is None:
            if entry_type != "task":
                raise PlanListError(
                    "entry.plan_root_required",
                    f"{section} 根条目必须是 task",
                )
            return

        parent = conn.execute(
            "SELECT entry_type FROM entry WHERE id=?",
            (parent_id,),
        ).fetchone()
        if parent is None:
            raise PlanListError("entry.parent_invalid", "父条目不存在", status=404)
        parent_type = str(parent["entry_type"])
        allowed = (
            (parent_type == "task" and entry_type in {"task", "argument", "test"})
            or (parent_type == "argument" and entry_type == "test")
            or (parent_type == "test" and entry_type == "test")
        )
        if not allowed:
            if parent_type == "argument":
                message = "argument 只允许 test 子条目"
            elif parent_type == "test":
                message = "test 只允许 test 子条目"
            elif entry_type == "argument":
                message = "argument 必须直接挂在 task 下"
            else:
                message = "task 只能挂在 task 下"
            raise PlanListError("entry.placement_invalid", message)

    @staticmethod
    def _ensure_key_available(
        conn: sqlite3.Connection,
        query: str,
        parameters: tuple[Any, ...],
        code: str,
    ) -> None:
        if conn.execute(query, parameters).fetchone() is not None:
            raise PlanListError(
                code,
                "资源 key 已在当前作用域使用",
                status=409,
            )

    def _next_topic_sort_key(self, conn: sqlite3.Connection, space_id: int) -> str:
        value = conn.execute(
            "SELECT MAX(sort_key) FROM topic WHERE space_id=?",
            (space_id,),
        ).fetchone()[0]
        return self._increment_sort_key(value)

    def _next_entry_sort_key(
        self,
        conn: sqlite3.Connection,
        section_id: int,
        parent_id: int | None,
    ) -> str:
        value = conn.execute(
            """
            SELECT MAX(sort_key) FROM entry
            WHERE section_id=? AND parent_id IS ? AND archived_at IS NULL
            """,
            (section_id, parent_id),
        ).fetchone()[0]
        return self._increment_sort_key(value)

    @staticmethod
    def _increment_sort_key(value: str | None) -> str:
        try:
            number = int(value or "0") + 10
        except (TypeError, ValueError):
            number = 10
        return f"{number:020d}"

    def _descendant_ids(self, conn: sqlite3.Connection, root_id: int) -> set[int]:
        rows = conn.execute(
            """
            WITH RECURSIVE descendants(id) AS (
                SELECT id FROM entry WHERE id=?
                UNION ALL
                SELECT child.id
                FROM entry AS child
                JOIN descendants AS parent ON child.parent_id=parent.id
            )
            SELECT id FROM descendants
            """,
            (root_id,),
        ).fetchall()
        return {int(row["id"]) for row in rows}

    def _topic_payload(
        self, conn: sqlite3.Connection, topic_internal_id: int
    ) -> dict[str, Any]:
        row = self._topic_with_refs_by_id(conn, topic_internal_id)
        payload = topic_to_dict(row)
        sections = conn.execute(
            """
            SELECT ts.*, t.public_id AS topic_public_id
            FROM topic_section ts
            JOIN topic t ON t.id=ts.topic_id
            WHERE ts.topic_id=?
            """,
            (topic_internal_id,),
        ).fetchall()
        by_role = {item["role"]: item for item in sections}
        payload["sections"] = [
            section_to_dict(by_role[role]) for role in SECTION_ROLES
        ]
        return payload

    def _entry_payload(
        self, conn: sqlite3.Connection, entry_internal_id: int
    ) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                   t.key AS topic_key, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE e.id=?
            """,
            (entry_internal_id,),
        ).fetchone()
        child_count = conn.execute(
            "SELECT COUNT(*) FROM entry WHERE parent_id=? AND archived_at IS NULL",
            (entry_internal_id,),
        ).fetchone()[0]
        codes = self._generated_codes_for_entry(conn, row)
        return entry_to_dict(
            row,
            children_count=child_count,
            extensions=self._extensions_for_entry(conn, entry_internal_id),
            plan_code=codes["plan_code"],
            argument_code=codes["argument_code"],
            test_code=codes["test_code"],
        )

    def _topic_event_state(
        self, conn: sqlite3.Connection, topic_internal_id: int
    ) -> dict[str, Any]:
        row = self._topic_with_refs_by_id(conn, topic_internal_id)
        payload = topic_to_dict(row)
        focus = conn.execute(
            """
            SELECT e.public_id
            FROM topic_section ts
            LEFT JOIN entry e ON e.id=ts.focus_entry_id
            WHERE ts.topic_id=? AND ts.role='C_STATE'
            """,
            (topic_internal_id,),
        ).fetchone()
        payload["focus_entry_id"] = (
            focus["public_id"] if focus is not None else None
        )
        payload["_internal_id"] = int(row["id"])
        payload["_origin_internal_id"] = int(
            row["origin_topic_id"] or row["id"]
        )
        return payload

    def _entry_event_state(
        self, conn: sqlite3.Connection, entry_internal_id: int
    ) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                   t.key AS topic_key, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE e.id=?
            """,
            (entry_internal_id,),
        ).fetchone()
        codes = self._generated_codes_for_entry(conn, row)
        payload = entry_to_dict(
            row,
            extensions=self._extensions_for_entry(conn, entry_internal_id),
            plan_code=codes["plan_code"],
            argument_code=codes["argument_code"],
            test_code=codes["test_code"],
        )
        payload["_internal_id"] = int(row["id"])
        payload["_section_role"] = row["section_role"]
        payload["_entry_type"] = row["entry_type"]
        payload["_sort_key"] = row["sort_key"]
        payload["_origin_internal_id"] = int(
            row["origin_entry_id"] or row["id"]
        )
        return payload

    @staticmethod
    def _generated_codes_for_entry(
        conn: sqlite3.Connection,
        entry_row: sqlite3.Row,
    ) -> dict[str, str | None]:
        empty = {
            "plan_code": None,
            "argument_code": None,
            "test_code": None,
        }
        if entry_row["section_role"] not in {"G_TOPIC", "P_PROGRESS"}:
            return empty
        rows = conn.execute(
            """
            SELECT e.*, ts.role AS section_role
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            WHERE e.section_id=? AND e.archived_at IS NULL
            """,
            (entry_row["section_id"],),
        ).fetchall()
        generated = derive_generated_codes(rows)
        entry_id = int(entry_row["id"])
        return {
            "plan_code": generated["plan_code"].get(entry_id),
            "argument_code": generated["argument_code"].get(entry_id),
            "test_code": generated["test_code"].get(entry_id),
        }

    @staticmethod
    def _extensions_for_entry(
        conn: sqlite3.Connection, entry_internal_id: int
    ) -> dict[str, dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT namespace, schema_version, payload_json
            FROM entry_extension
            WHERE entry_id=?
            ORDER BY namespace
            """,
            (entry_internal_id,),
        ).fetchall()
        return {
            row["namespace"]: {
                "schema_version": row["schema_version"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in rows
        }

    @staticmethod
    def _extension_row(
        conn: sqlite3.Connection, entry_id: int, namespace: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT * FROM entry_extension
            WHERE entry_id=? AND namespace=?
            """,
            (entry_id, namespace),
        ).fetchone()
        if row is None:
            raise PlanListError(
                "extension.not_found", "扩展 namespace 不存在", status=404
            )
        return row

    @staticmethod
    def _upsert_extension(
        conn: sqlite3.Connection,
        *,
        entry_id: int,
        namespace: str,
        schema_version: int,
        payload: dict[str, Any],
        revision: int,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO entry_extension(
                entry_id, namespace, schema_version, payload_json,
                created_revision, updated_revision, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entry_id, namespace) DO UPDATE SET
                schema_version=excluded.schema_version,
                payload_json=excluded.payload_json,
                updated_revision=excluded.updated_revision,
                updated_at=excluded.updated_at
            """,
            (
                entry_id,
                namespace,
                schema_version,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                revision,
                revision,
                created_at,
                created_at,
            ),
        )

    @staticmethod
    def _topic_with_refs_by_id(
        conn: sqlite3.Connection, topic_internal_id: int
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                   o.public_id AS origin_topic_public_id
            FROM topic t
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN topic o ON o.id=t.origin_topic_id
            WHERE t.id=?
            """,
            (topic_internal_id,),
        ).fetchone()
        if row is None:
            raise PlanListError("topic.not_found", "Topic 不存在", status=404)
        return row

    def _space(
        self,
        conn: sqlite3.Connection,
        identifier: str,
        *,
        by_internal: bool = False,
        allow_archived: bool = False,
    ) -> sqlite3.Row:
        column = "id" if by_internal else "public_id"
        row = conn.execute(
            f"SELECT * FROM plan_space WHERE {column}=?", (identifier,)
        ).fetchone()
        if row is None:
            raise PlanListError("space.not_found", "Plan Space 不存在", status=404)
        if row["status"] == "archived" and not allow_archived:
            raise PlanListError("space.archived", "Plan Space 已归档", status=409)
        return row

    @staticmethod
    def _stage(
        conn: sqlite3.Connection, space_id: int, public_id: str
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM stage WHERE space_id=? AND public_id=?",
            (space_id, public_id),
        ).fetchone()
        if row is None:
            raise PlanListError("stage.not_found", "Stage 不存在", status=404)
        return row

    @staticmethod
    def _active_stage(
        conn: sqlite3.Connection, space_id: int, *, required: bool = True
    ) -> sqlite3.Row | None:
        row = conn.execute(
            "SELECT * FROM stage WHERE space_id=? AND status='active'",
            (space_id,),
        ).fetchone()
        if required and row is None:
            raise PlanListError("stage.not_active", "没有 active Stage", status=409)
        return row

    def _require_active_stage(
        self, conn: sqlite3.Connection, space_id: int
    ) -> sqlite3.Row:
        stage = self._active_stage(conn, space_id, required=True)
        assert stage is not None
        return stage

    @staticmethod
    def _topic(
        conn: sqlite3.Connection,
        space_id: int,
        identifier: str,
        *,
        by_internal: bool = False,
    ) -> sqlite3.Row:
        column = "id" if by_internal else "public_id"
        row = conn.execute(
            f"SELECT * FROM topic WHERE space_id=? AND {column}=?",
            (space_id, identifier),
        ).fetchone()
        if row is None:
            raise PlanListError("topic.not_found", "Topic 不存在", status=404)
        return row

    @staticmethod
    def _section(
        conn: sqlite3.Connection, topic_id: int, role: str
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM topic_section WHERE topic_id=? AND role=?",
            (topic_id, role),
        ).fetchone()
        if row is None:
            raise PlanListError(
                "topic.section_missing", f"Topic 缺少固定 Section {role}", status=409
            )
        return row

    @staticmethod
    def _section_with_focus(
        conn: sqlite3.Connection,
        topic_id: int,
        role: str = "C_STATE",
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT ts.*, t.public_id AS topic_public_id,
                   fe.public_id AS focus_entry_public_id,
                   fe.key AS focus_entry_key,
                   fe.entry_type AS focus_entry_type,
                   fe.status AS focus_entry_status,
                   fe.title AS focus_entry_title,
                   fe.archived_at AS focus_entry_archived_at,
                   fts.role AS focus_section_role,
                   ft.key AS focus_topic_key,
                   fs.key AS focus_space_key
            FROM topic_section AS ts
            JOIN topic AS t ON t.id=ts.topic_id
            LEFT JOIN entry AS fe ON fe.id=ts.focus_entry_id
            LEFT JOIN topic_section AS fts ON fts.id=fe.section_id
            LEFT JOIN topic AS ft ON ft.id=fts.topic_id
            LEFT JOIN plan_space AS fs ON fs.id=ft.space_id
            WHERE ts.topic_id=? AND ts.role=?
            """,
            (topic_id, role),
        ).fetchone()
        if row is None:
            raise PlanListError(
                "topic.section_missing",
                f"Topic 缺少固定 Section {role}",
                status=409,
            )
        return row

    def _current_focus_payload(
        self,
        conn: sqlite3.Connection,
        topic_id: int,
    ) -> dict[str, Any] | None:
        section = self._section_with_focus(conn, topic_id)
        rows = conn.execute(
            """
            SELECT e.*, ts.role AS section_role
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            WHERE ts.topic_id=? AND e.archived_at IS NULL
            """,
            (topic_id,),
        ).fetchall()
        return section_focus_to_dict(section, derive_generated_codes(rows))

    @staticmethod
    def _require_topic_active(topic: sqlite3.Row) -> None:
        if topic["archived_at"] is not None:
            raise PlanListError("topic.archived", "Topic 已归档", status=409)

    def _entry(
        self, conn: sqlite3.Connection, space_id: int, public_id: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, ts.topic_id AS topic_id,
                   t.public_id AS topic_public_id, t.archived_at AS topic_archived_at,
                   t.key AS topic_key, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE t.space_id=? AND e.public_id=?
            """,
            (space_id, public_id),
        ).fetchone()
        if row is None:
            raise PlanListError("entry.not_found", "Entry 不存在", status=404)
        return row

    def _entry_by_ref(
        self,
        conn: sqlite3.Connection,
        space: sqlite3.Row,
        ref: str,
    ) -> sqlite3.Row:
        parsed = parse_resource_ref(ref)
        if parsed["kind"] != "ENT":
            raise PlanListError(
                "relation.target_invalid",
                "关系目标必须是 ENT: ref",
            )
        if parsed["space_key"] != space["key"]:
            raise PlanListError(
                "relation.target_invalid",
                "关系目标必须位于同一 Space",
            )
        role = {
            "C": "C_STATE",
            "G": "G_TOPIC",
            "P": "P_PROGRESS",
        }[parsed["section"]]
        row = conn.execute(
            """
            SELECT e.public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            WHERE t.space_id=? AND t.key=? AND ts.role=? AND e.key=?
            """,
            (space["id"], parsed["topic_key"], role, parsed["key"]),
        ).fetchone()
        if row is None:
            raise PlanListError("entry.not_found", "关系目标不存在", status=404)
        return self._entry(conn, space["id"], row["public_id"])

    @staticmethod
    def _validate_related_refs(
        conn: sqlite3.Connection,
        refs: list[str],
    ) -> None:
        for ref in refs:
            if not ref.startswith(("SPC:", "STG:", "TOP:", "ENT:")):
                continue
            if not resource_ref_exists(conn, ref):
                raise PlanListError(
                    "entry.related_ref_not_found",
                    f"相关页面不存在: {ref}",
                    status=404,
                )

    def _entry_by_id(
        self, conn: sqlite3.Connection, space_id: int, internal_id: int
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, ts.topic_id AS topic_id,
                   t.public_id AS topic_public_id, t.archived_at AS topic_archived_at,
                   t.key AS topic_key, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE t.space_id=? AND e.id=?
            """,
            (space_id, internal_id),
        ).fetchone()
        if row is None:
            raise PlanListError("entry.not_found", "Entry 不存在", status=404)
        return row

    def _require_entry_writable(
        self, conn: sqlite3.Connection, entry: sqlite3.Row
    ) -> None:
        if entry["topic_archived_at"] is not None:
            raise PlanListError("topic.archived", "Entry 所属 Topic 已归档", status=409)
        if entry["archived_at"] is not None:
            raise PlanListError("entry.archived", "Entry 已归档", status=409)
        parent_id = entry["parent_id"]
        while parent_id is not None:
            parent = conn.execute(
                "SELECT parent_id, archived_at FROM entry WHERE id=?",
                (parent_id,),
            ).fetchone()
            if parent is None:
                break
            if parent["archived_at"] is not None:
                raise PlanListError(
                    "entry.parent_archived", "Entry 的祖先已归档", status=409
                )
            parent_id = parent["parent_id"]

    @staticmethod
    def _all_topic_rows(
        conn: sqlite3.Connection, space_id: int
    ) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT * FROM topic WHERE space_id=? ORDER BY sort_key, id",
            (space_id,),
        ).fetchall()

    @staticmethod
    def _all_entry_rows(
        conn: sqlite3.Connection, space_id: int
    ) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT e.* FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            WHERE t.space_id=?
            ORDER BY t.sort_key, ts.role, e.sort_key, e.id
            """,
            (space_id,),
        ).fetchall()

    @staticmethod
    def _all_relation_rows(
        conn: sqlite3.Connection, space_id: int
    ) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT r.*, f.public_id AS from_public_id,
                   t.public_id AS to_public_id,
                   'ENT:' || fs.key || '.' || ft.key || '.' ||
                     substr(fsect.role, 1, 1) || '.' || f.key AS from_ref,
                   'ENT:' || ts_space.key || '.' || tt.key || '.' ||
                     substr(tsect.role, 1, 1) || '.' || t.key AS to_ref
            FROM entry_relation r
            JOIN entry f ON f.id=r.from_entry_id
            JOIN entry t ON t.id=r.to_entry_id
            JOIN topic_section fsect ON fsect.id=f.section_id
            JOIN topic_section tsect ON tsect.id=t.section_id
            JOIN topic ft ON ft.id=fsect.topic_id
            JOIN topic tt ON tt.id=tsect.topic_id
            JOIN plan_space fs ON fs.id=ft.space_id
            JOIN plan_space ts_space ON ts_space.id=tt.space_id
            WHERE ft.space_id=?
            ORDER BY r.id
            """,
            (space_id,),
        ).fetchall()

    @staticmethod
    def _relation_by_id(conn: sqlite3.Connection, relation_id: int) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT r.*, f.public_id AS from_public_id,
                   t.public_id AS to_public_id,
                   'ENT:' || fs.key || '.' || ft.key || '.' ||
                     substr(fsect.role, 1, 1) || '.' || f.key AS from_ref,
                   'ENT:' || ts_space.key || '.' || tt.key || '.' ||
                     substr(tsect.role, 1, 1) || '.' || t.key AS to_ref
            FROM entry_relation r
            JOIN entry f ON f.id=r.from_entry_id
            JOIN entry t ON t.id=r.to_entry_id
            JOIN topic_section fsect ON fsect.id=f.section_id
            JOIN topic_section tsect ON tsect.id=t.section_id
            JOIN topic ft ON ft.id=fsect.topic_id
            JOIN topic tt ON tt.id=tsect.topic_id
            JOIN plan_space fs ON fs.id=ft.space_id
            JOIN plan_space ts_space ON ts_space.id=tt.space_id
            WHERE r.id=?
            """,
            (relation_id,),
        ).fetchone()
        if row is None:
            raise PlanListError("relation.not_found", "关系不存在", status=404)
        return row

    @staticmethod
    def _relation_by_id_or_public(
        conn: sqlite3.Connection, identifier: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT r.*, f.public_id AS from_public_id,
                   t.public_id AS to_public_id,
                   'ENT:' || fs.key || '.' || ft.key || '.' ||
                     substr(fsect.role, 1, 1) || '.' || f.key AS from_ref,
                   'ENT:' || ts_space.key || '.' || tt.key || '.' ||
                     substr(tsect.role, 1, 1) || '.' || t.key AS to_ref
            FROM entry_relation r
            JOIN entry f ON f.id=r.from_entry_id
            JOIN entry t ON t.id=r.to_entry_id
            JOIN topic_section fsect ON fsect.id=f.section_id
            JOIN topic_section tsect ON tsect.id=t.section_id
            JOIN topic ft ON ft.id=fsect.topic_id
            JOIN topic tt ON tt.id=tsect.topic_id
            JOIN plan_space fs ON fs.id=ft.space_id
            JOIN plan_space ts_space ON ts_space.id=tt.space_id
            WHERE r.public_id=?
            """,
            (identifier,),
        ).fetchone()
        if row is None:
            raise PlanListError("relation.not_found", "关系不存在", status=404)
        return row

    def _validate_structure(
        self, conn: sqlite3.Connection, space_id: int
    ) -> list[str]:
        from .queries import Queries

        return Queries(self.database).structure_errors(conn, space_id)

    @staticmethod
    def _assert_expected(space: sqlite3.Row, expected: int | None) -> None:
        if expected is not None and int(expected) != int(space["head_revision"]):
            raise PlanListError(
                "entry.revision_conflict",
                f"expected_revision={expected}，当前={space['head_revision']}",
                status=409,
                details={
                    "expected_revision": int(expected),
                    "actual_revision": int(space["head_revision"]),
                },
            )

    @staticmethod
    def _next_revision(conn: sqlite3.Connection, space_id: int) -> int:
        row = conn.execute(
            "SELECT head_revision FROM plan_space WHERE id=?", (space_id,)
        ).fetchone()
        revision = int(row["head_revision"]) + 1
        conn.execute(
            "UPDATE plan_space SET head_revision=?, updated_at=? WHERE id=?",
            (revision, now_iso(), space_id),
        )
        return revision

    def _event(
        self,
        conn: sqlite3.Connection,
        space_id: int,
        revision: int,
        entity_type: str,
        entity_id: str,
        action: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str,
    ) -> None:
        sequence = conn.execute(
            """
            SELECT COALESCE(MAX(event_sequence), 0)+1
            FROM change_event WHERE space_id=? AND revision=?
            """,
            (space_id, revision),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO change_event(
                space_id, revision, event_sequence, entity_type, entity_id,
                action, before_json, after_json, request_id, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                space_id,
                revision,
                sequence,
                entity_type,
                entity_id,
                action,
                json.dumps(before, ensure_ascii=False, sort_keys=True) if before else None,
                json.dumps(after, ensure_ascii=False, sort_keys=True) if after else None,
                request_id,
                now_iso(),
            ),
        )

    def _insert_snapshot(
        self,
        conn: sqlite3.Connection,
        *,
        space_id: int,
        stage_id: int | None,
        scope_type: str,
        revision: int,
        filters: dict[str, Any],
        format: str,
        result: dict[str, Any],
    ) -> int:
        stored_path = Path(result["path"]).resolve().relative_to(
            self.database.root.resolve()
        ).as_posix()
        cur = conn.execute(
            """
            INSERT INTO snapshot(
                public_id, space_id, stage_id, scope_type, revision,
                filters_json, format, path, content_sha256, file_sha256,
                topic_count, entry_count, relation_count, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result["id"],
                space_id,
                stage_id,
                scope_type,
                revision,
                json.dumps(filters, ensure_ascii=False, sort_keys=True),
                format,
                stored_path,
                result["content_sha256"],
                result["file_sha256"],
                result["topic_count"],
                result["entry_count"],
                result["relation_count"],
                now_iso(),
            ),
        )
        return int(cur.lastrowid)

    @staticmethod
    def _receipt(conn: sqlite3.Connection, request_id: str) -> dict[str, Any] | None:
        row = conn.execute(
            "SELECT response_json FROM request_receipt WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        result = json.loads(row["response_json"])
        result["replayed"] = True
        return result

    @staticmethod
    def _store_receipt(
        conn: sqlite3.Connection,
        request_id: str,
        space_id: int | None,
        operation: str,
        result: dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO request_receipt(
                request_id, space_id, operation, revision,
                response_json, created_at
            ) VALUES(?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                space_id,
                operation,
                int(result["revision"]),
                json.dumps(result, ensure_ascii=False, sort_keys=True),
                now_iso(),
            ),
        )

    def _write(
        self,
        request_id: str,
        operation_name: str,
        operation: Callable[[sqlite3.Connection], tuple[dict, int | None, bool]],
    ) -> dict[str, Any]:
        del request_id, operation_name
        with self.database.transaction() as conn:
            result, _space_id, _replayed = operation(conn)
            return result
