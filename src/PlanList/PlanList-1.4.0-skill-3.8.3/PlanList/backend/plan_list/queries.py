"""Read-only PlanList queries and structural validation."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .extractor import (
    entry_to_dict,
    relation_to_dict,
    section_focus_to_dict,
    section_to_dict,
    snapshot_to_dict,
    space_to_dict,
    stage_to_dict,
    topic_to_dict,
)
from .models import (
    SECTION_CODE_BY_ROLE,
    SECTION_ROLES,
    PlanListError,
    derive_generated_codes,
    entry_ref,
    parse_resource_ref,
    space_ref,
    stage_ref,
    topic_ref,
    validate_related_refs,
    validate_resource_key,
)

_ROLE_BY_SHORT = {
    "C": "C_STATE",
    "G": "G_TOPIC",
    "P": "P_PROGRESS",
}


def resource_ref_exists(conn: sqlite3.Connection, ref: str) -> bool:
    parsed = parse_resource_ref(ref)
    if parsed["kind"] == "SPC":
        row = conn.execute(
            "SELECT 1 FROM plan_space WHERE key=?",
            (parsed["space_key"],),
        ).fetchone()
    elif parsed["kind"] == "STG":
        row = conn.execute(
            """
            SELECT 1 FROM stage st
            JOIN plan_space s ON s.id=st.space_id
            WHERE s.key=? AND st.key=?
            """,
            (parsed["space_key"], parsed["stage_key"]),
        ).fetchone()
    elif parsed["kind"] == "TOP":
        row = conn.execute(
            """
            SELECT 1 FROM topic t
            JOIN plan_space s ON s.id=t.space_id
            WHERE s.key=? AND t.key=?
            """,
            (parsed["space_key"], parsed["topic_key"]),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT 1 FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            WHERE s.key=? AND t.key=? AND ts.role=? AND e.key=?
            """,
            (
                parsed["space_key"],
                parsed["topic_key"],
                _ROLE_BY_SHORT[parsed["section"]],
                parsed["key"],
            ),
        ).fetchone()
    return row is not None


class Queries:
    def __init__(self, database) -> None:
        self.database = database

    def workspace(self) -> dict[str, Any]:
        meta = self.database.meta()
        focus = self.database.state_get("focus")
        focus_ref = None
        if focus and focus.get("space_id"):
            with self.database.connection(readonly=True) as conn:
                space = conn.execute(
                    "SELECT key FROM plan_space WHERE public_id=?",
                    (focus["space_id"],),
                ).fetchone()
                if space is not None:
                    stage = None
                    if focus.get("stage_id"):
                        stage = conn.execute(
                            """
                            SELECT st.key
                            FROM stage st
                            JOIN plan_space s ON s.id=st.space_id
                            WHERE s.public_id=? AND st.public_id=?
                            """,
                            (focus["space_id"], focus["stage_id"]),
                        ).fetchone()
                    focus_ref = (
                        stage_ref(space["key"], stage["key"])
                        if stage is not None
                        else space_ref(space["key"])
                    )
        return {
            "id": meta["workspace_id"],
            "application_version": meta["application_version"],
            "schema_version": int(meta["schema_version"]),
            "workspace_path": str(self.database.workspace),
            "created_at": meta["created_at"],
            "focus": focus,
            "focus_ref": focus_ref,
        }

    def list_spaces(self, *, include_archived: bool = False) -> list[dict[str, Any]]:
        with self.database.connection(readonly=True) as conn:
            rows = conn.execute(
                """
                SELECT s.*, f.public_id AS fork_public_id,
                       st.public_id AS active_stage_id,
                       st.name AS active_stage_name,
                       st.key AS active_stage_key,
                       (SELECT COUNT(*) FROM topic t
                        WHERE t.space_id=s.id AND t.archived_at IS NULL)
                         AS topic_count,
                       (SELECT COUNT(*) FROM entry e
                        JOIN topic_section ts ON ts.id=e.section_id
                        JOIN topic t ON t.id=ts.topic_id
                        WHERE t.space_id=s.id
                          AND t.archived_at IS NULL
                          AND e.archived_at IS NULL) AS entry_count
                FROM plan_space AS s
                LEFT JOIN plan_space AS f ON f.id=s.forked_from_space_id
                LEFT JOIN stage AS st
                  ON st.space_id=s.id AND st.status='active'
                WHERE (? OR s.status='active')
                ORDER BY s.updated_at DESC, s.id DESC
                """,
                (1 if include_archived else 0,),
            ).fetchall()
        result = []
        for row in rows:
            payload = space_to_dict(row, fork_public_id=row["fork_public_id"])
            payload.update(
                {
                    "active_stage": (
                        {
                            "id": row["active_stage_id"],
                            "key": row["active_stage_key"],
                            "ref": stage_ref(
                                str(row["key"]),
                                str(row["active_stage_key"]),
                            ),
                            "name": row["active_stage_name"],
                        }
                        if row["active_stage_id"]
                        else None
                    ),
                    "topic_count": row["topic_count"],
                    "entry_count": row["entry_count"],
                }
            )
            result.append(payload)
        return result

    def get_space(self, public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            row = self._space_row(conn, public_id, allow_archived=True)
            fork = None
            if row["forked_from_space_id"] is not None:
                fork_row = conn.execute(
                    "SELECT public_id FROM plan_space WHERE id=?",
                    (row["forked_from_space_id"],),
                ).fetchone()
                fork = str(fork_row["public_id"]) if fork_row else None
            stages = self._stage_rows(conn, row["id"])
            counts = conn.execute(
                """
                SELECT
                  (SELECT COUNT(*) FROM topic t
                   WHERE t.space_id=? AND t.archived_at IS NULL) AS topic_count,
                  (SELECT COUNT(*) FROM entry e
                   JOIN topic_section ts ON ts.id=e.section_id
                   JOIN topic t ON t.id=ts.topic_id
                   WHERE t.space_id=? AND t.archived_at IS NULL
                     AND e.archived_at IS NULL) AS entry_count
                """,
                (row["id"], row["id"]),
            ).fetchone()
        payload = space_to_dict(row, fork_public_id=fork)
        payload["topic_count"] = counts["topic_count"]
        payload["entry_count"] = counts["entry_count"]
        payload["stages"] = [
            stage_to_dict(stage, space_key=row["key"]) for stage in stages
        ]
        return payload

    def list_stages(self, space_public_id: str) -> list[dict[str, Any]]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            rows = self._stage_rows(conn, space["id"])
        return [stage_to_dict(row) for row in rows]

    def revision(self, space_public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            row = self._space_row(conn, space_public_id, allow_archived=True)
        return {"space_id": row["public_id"], "revision": row["head_revision"]}

    def owner_space_id(self, resource_type: str, public_id: str) -> str:
        with self.database.connection(readonly=True) as conn:
            if resource_type == "topic":
                row = conn.execute(
                    """
                    SELECT s.public_id
                    FROM topic t
                    JOIN plan_space s ON s.id=t.space_id
                    WHERE t.public_id=?
                    """,
                    (public_id,),
                ).fetchone()
                code = "topic.not_found"
            elif resource_type == "stage":
                row = conn.execute(
                    """
                    SELECT s.public_id
                    FROM stage st
                    JOIN plan_space s ON s.id=st.space_id
                    WHERE st.public_id=?
                    """,
                    (public_id,),
                ).fetchone()
                code = "stage.not_found"
            elif resource_type == "entry":
                row = conn.execute(
                    """
                    SELECT s.public_id
                    FROM entry e
                    JOIN topic_section ts ON ts.id=e.section_id
                    JOIN topic t ON t.id=ts.topic_id
                    JOIN plan_space s ON s.id=t.space_id
                    WHERE e.public_id=?
                    """,
                    (public_id,),
                ).fetchone()
                code = "entry.not_found"
            else:
                raise PlanListError(
                    "resource.type_invalid",
                    f"未知资源类型: {resource_type}",
                )
        if row is None:
            raise PlanListError(code, "资源不存在", status=404)
        return str(row["public_id"])

    def get_topic(self, topic_public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            row = conn.execute(
                """
                SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                       o.public_id AS origin_topic_public_id
                FROM topic AS t
                JOIN plan_space AS s ON s.id=t.space_id
                LEFT JOIN topic AS o ON o.id=t.origin_topic_id
                WHERE t.public_id=?
                """,
                (topic_public_id,),
            ).fetchone()
        if row is None:
            raise PlanListError("topic.not_found", "Topic 不存在", status=404)
        return topic_to_dict(row)

    def get_stage(self, stage_public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            row = conn.execute(
                """
                SELECT st.*, s.key AS space_key,
                       sn.public_id AS sealed_snapshot_public_id
                FROM stage AS st
                JOIN plan_space AS s ON s.id=st.space_id
                LEFT JOIN snapshot AS sn ON sn.id=st.sealed_snapshot_id
                WHERE st.public_id=?
                """,
                (stage_public_id,),
            ).fetchone()
        if row is None:
            raise PlanListError("stage.not_found", "Stage 不存在", status=404)
        return stage_to_dict(row)

    def list_topics(
        self,
        space_public_id: str,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            rows = conn.execute(
                """
                SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                       o.public_id AS origin_topic_public_id,
                       (SELECT COUNT(*) FROM entry e
                        JOIN topic_section ts ON ts.id=e.section_id
                        WHERE ts.topic_id=t.id AND e.archived_at IS NULL)
                         AS entry_count
                FROM topic AS t
                JOIN plan_space AS s ON s.id=t.space_id
                LEFT JOIN topic AS o ON o.id=t.origin_topic_id
                WHERE t.space_id=?
                  AND (? OR t.archived_at IS NULL)
                ORDER BY t.sort_key, t.public_id
                """,
                (space["id"], 1 if include_archived else 0),
            ).fetchall()
        result = []
        for row in rows:
            payload = topic_to_dict(row)
            payload["entry_count"] = row["entry_count"]
            result.append(payload)
        return result

    def topic_tree(
        self,
        space_public_id: str,
        topic_public_id: str,
        *,
        depth: int = 100,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        depth = max(1, min(int(depth), 100))
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            topic = self._topic_row(conn, space["id"], topic_public_id)
            section_rows = conn.execute(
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
                WHERE ts.topic_id=?
                """,
                (topic["id"],),
            ).fetchall()
            entry_rows = conn.execute(
                """
                SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                       t.key AS topic_key, s.key AS space_key,
                       p.public_id AS parent_public_id, p.key AS parent_key,
                       o.public_id AS origin_entry_public_id
                FROM entry AS e
                JOIN topic_section AS ts ON ts.id=e.section_id
                JOIN topic AS t ON t.id=ts.topic_id
                JOIN plan_space AS s ON s.id=t.space_id
                LEFT JOIN entry AS p ON p.id=e.parent_id
                LEFT JOIN entry AS o ON o.id=e.origin_entry_id
                WHERE ts.topic_id=?
                  AND (? OR e.archived_at IS NULL)
                ORDER BY e.sort_key, e.public_id
                """,
                (topic["id"], 1 if include_archived else 0),
            ).fetchall()
            extensions_map = self._extensions_map(
                conn, [int(row["id"]) for row in entry_rows]
            )
        generated_codes = derive_generated_codes(entry_rows)
        sections_by_role = {
            row["role"]: section_to_dict(
                row,
                focus=section_focus_to_dict(row, generated_codes),
            )
            for row in section_rows
        }
        children: dict[int | None, list[sqlite3.Row]] = {}
        for row in entry_rows:
            children.setdefault(row["parent_id"], []).append(row)
        for values in children.values():
            values.sort(key=lambda row: (row["sort_key"], row["public_id"]))

        def build(row: sqlite3.Row, remaining: int) -> dict[str, Any]:
            child_rows = children.get(int(row["id"]), [])
            payload = entry_to_dict(
                row,
                children_count=len(child_rows),
                extensions=extensions_map.get(int(row["id"]), {}),
                plan_code=generated_codes["plan_code"].get(int(row["id"])),
                argument_code=generated_codes["argument_code"].get(int(row["id"])),
                test_code=generated_codes["test_code"].get(int(row["id"])),
            )
            payload["children"] = (
                [build(child, remaining - 1) for child in child_rows]
                if remaining > 1
                else []
            )
            return payload

        sections = []
        for role in SECTION_ROLES:
            section = sections_by_role.get(role)
            if section is None:
                raise PlanListError(
                    "topic.section_missing",
                    f"topic {topic_public_id} 缺少固定 section {role}",
                    status=409,
                )
            roots = children.get(None, [])
            matching = [
                row for row in roots if row["section_role"] == role
            ]
            section["entries"] = [build(row, depth) for row in matching]
            section["entry_count"] = len(
                [row for row in entry_rows if row["section_role"] == role]
            )
            sections.append(section)
        return {
            "space_id": space["public_id"],
            "revision": space["head_revision"],
            "topic": topic_to_dict(topic),
            "sections": sections,
        }

    def current_state(
        self,
        space_public_id: str,
        topic_public_id: str,
    ) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            topic = self._topic_row(conn, space["id"], topic_public_id)
            section = conn.execute(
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
                WHERE ts.topic_id=? AND ts.role='C_STATE'
                """,
                (topic["id"],),
            ).fetchone()
            if section is None:
                raise PlanListError(
                    "topic.section_missing",
                    f"topic {topic_public_id} 缺少 C_STATE section",
                    status=409,
                )
            entry_rows = conn.execute(
                """
                SELECT e.*, ts.role AS section_role
                FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                WHERE ts.topic_id=? AND e.archived_at IS NULL
                """,
                (topic["id"],),
            ).fetchall()
            generated_codes = derive_generated_codes(entry_rows)
            focus = section_focus_to_dict(section, generated_codes)
            entry_count = conn.execute(
                """
                SELECT COUNT(*) FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                WHERE ts.topic_id=? AND ts.role='C_STATE'
                  AND e.archived_at IS NULL
                """,
                (topic["id"],),
            ).fetchone()[0]
        return {
            "topic_id": topic["public_id"],
            "topic_ref": topic_ref(space["key"], topic["key"]),
            "entry_count": int(entry_count),
            "focus": focus,
        }

    def get_entry(self, space_public_id: str, entry_public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            row = self._entry_row(conn, space["id"], entry_public_id)
            relations = conn.execute(
                """
                SELECT r.*, f.public_id AS from_public_id,
                       t.public_id AS to_public_id,
                       'ENT:' || fs.key || '.' || ft.key || '.' ||
                         substr(fsect.role, 1, 1) || '.' || f.key AS from_ref,
                       'ENT:' || ts_space.key || '.' || tt.key || '.' ||
                         substr(tsect.role, 1, 1) || '.' || t.key AS to_ref
                FROM entry_relation AS r
                JOIN entry AS f ON f.id=r.from_entry_id
                JOIN entry AS t ON t.id=r.to_entry_id
                JOIN topic_section AS fsect ON fsect.id=f.section_id
                JOIN topic_section AS tsect ON tsect.id=t.section_id
                JOIN topic AS ft ON ft.id=fsect.topic_id
                JOIN topic AS tt ON tt.id=tsect.topic_id
                JOIN plan_space AS fs ON fs.id=ft.space_id
                JOIN plan_space AS ts_space ON ts_space.id=tt.space_id
                WHERE r.from_entry_id=? OR r.to_entry_id=?
                ORDER BY r.relation_type, r.id
                """,
                (row["id"], row["id"]),
            ).fetchall()
            child_count = conn.execute(
                "SELECT COUNT(*) FROM entry WHERE parent_id=? AND archived_at IS NULL",
                (row["id"],),
            ).fetchone()[0]
            child_status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM entry
                WHERE parent_id=? AND archived_at IS NULL
                GROUP BY status
                """,
                (row["id"],),
            ).fetchall()
            history = self._history_rows(conn, space["id"], entry_public_id)
            extensions = self._extensions_map(conn, [int(row["id"])]).get(
                int(row["id"]), {}
            )
            generated_codes = {}
            if row["section_role"] in {"G_TOPIC", "P_PROGRESS"}:
                topic_entries = conn.execute(
                    """
                    SELECT e.*, ts.role AS section_role
                    FROM entry e
                    JOIN topic_section ts ON ts.id=e.section_id
                    WHERE ts.topic_id=(
                        SELECT topic_id FROM topic_section WHERE id=?
                    ) AND e.archived_at IS NULL
                    """,
                    (row["section_id"],),
                ).fetchall()
                generated_codes = derive_generated_codes(topic_entries)
        payload = entry_to_dict(
            row,
            children_count=child_count,
            extensions=extensions,
            plan_code=generated_codes.get("plan_code", {}).get(int(row["id"])),
            argument_code=generated_codes.get("argument_code", {}).get(
                int(row["id"])
            ),
            test_code=generated_codes.get("test_code", {}).get(int(row["id"])),
        )
        payload["topic"] = {
            "id": row["topic_public_id"],
            "title": row["topic_title"],
        }
        payload["relations"] = [relation_to_dict(item) for item in relations]
        payload["history"] = history
        children_summary = {
            "total": sum(int(item["count"]) for item in child_status_rows),
            **{
                status: sum(
                    int(item["count"])
                    for item in child_status_rows
                    if item["status"] == status
                )
                for status in (
                    "open",
                    "active",
                    "blocked",
                    "done",
                    "cancelled",
                )
            },
        }
        warnings = []
        if row["entry_type"] == "test" and children_summary["total"]:
            if children_summary["blocked"]:
                warnings.append("test.child_blocked")
            if children_summary["cancelled"]:
                warnings.append("test.child_cancelled")
            unfinished = children_summary["open"] + children_summary["active"]
            if row["status"] == "done" and unfinished:
                warnings.append("test.done_with_unfinished_children")
        payload["children_summary"] = children_summary
        payload["warnings"] = warnings
        return payload

    def history(self, space_public_id: str, entry_public_id: str) -> list[dict[str, Any]]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            self._entry_row(conn, space["id"], entry_public_id)
            return self._history_rows(conn, space["id"], entry_public_id)

    def search(
        self,
        space_public_id: str,
        query: str,
        *,
        limit: int = 100,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        text = str(query or "").strip()
        if not text:
            return {"entries": [], "truncated": False}
        limit = max(1, min(int(limit), 500))
        pattern = f"%{text}%"
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            rows = conn.execute(
                """
                SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                       t.key AS topic_key, s.key AS space_key,
                       p.public_id AS parent_public_id, p.key AS parent_key,
                       o.public_id AS origin_entry_public_id
                FROM entry AS e
                JOIN topic_section AS ts ON ts.id=e.section_id
                JOIN topic AS t ON t.id=ts.topic_id
                JOIN plan_space AS s ON s.id=t.space_id
                LEFT JOIN entry AS p ON p.id=e.parent_id
                LEFT JOIN entry AS o ON o.id=e.origin_entry_id
                WHERE t.space_id=?
                  AND (? OR (e.archived_at IS NULL AND t.archived_at IS NULL))
                  AND (
                    e.title LIKE ?
                    OR json_extract(e.content_json, '$.text') LIKE ?
                  )
                ORDER BY e.updated_at DESC, e.public_id
                LIMIT ?
                """,
                (
                    space["id"],
                    1 if include_archived else 0,
                    pattern,
                    pattern,
                    limit + 1,
                ),
            ).fetchall()
            truncated = len(rows) > limit
            rows = rows[:limit]
            extensions_map = self._extensions_map(
                conn, [int(row["id"]) for row in rows]
            )
            generated_codes = {}
            structural_section_ids = sorted(
                {
                    int(row["section_id"])
                    for row in rows
                    if row["section_role"] in {"G_TOPIC", "P_PROGRESS"}
                }
            )
            if structural_section_ids:
                structural_rows = conn.execute(
                    """
                    SELECT e.*, ts.role AS section_role
                    FROM entry e
                    JOIN topic_section ts ON ts.id=e.section_id
                    WHERE e.archived_at IS NULL
                      AND e.section_id IN (SELECT value FROM json_each(?))
                    """,
                    (json.dumps(structural_section_ids),),
                ).fetchall()
                generated_codes = derive_generated_codes(structural_rows)
        return {
            "entries": [
                entry_to_dict(
                    row,
                    children_count=0,
                    extensions=extensions_map.get(int(row["id"]), {}),
                    plan_code=generated_codes.get("plan_code", {}).get(
                        int(row["id"])
                    ),
                    argument_code=generated_codes.get("argument_code", {}).get(
                        int(row["id"])
                    ),
                    test_code=generated_codes.get("test_code", {}).get(
                        int(row["id"])
                    ),
                )
                for row in rows
            ],
            "truncated": truncated,
        }

    def list_snapshots(self, space_public_id: str) -> list[dict[str, Any]]:
        with self.database.connection(readonly=True) as conn:
            space = self._space_row(conn, space_public_id, allow_archived=True)
            rows = conn.execute(
                """
                SELECT x.*, s.public_id AS space_public_id, s.key AS space_key,
                       st.public_id AS stage_public_id, st.key AS stage_key
                FROM snapshot AS x
                JOIN plan_space AS s ON s.id=x.space_id
                LEFT JOIN stage AS st ON st.id=x.stage_id
                WHERE x.space_id=?
                ORDER BY x.created_at DESC, x.id DESC
                """,
                (space["id"],),
            ).fetchall()
        return [snapshot_to_dict(row) for row in rows]

    def get_snapshot(self, snapshot_public_id: str) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            row = conn.execute(
                """
                SELECT x.*, s.public_id AS space_public_id, s.key AS space_key,
                       st.public_id AS stage_public_id, st.key AS stage_key
                FROM snapshot AS x
                JOIN plan_space AS s ON s.id=x.space_id
                LEFT JOIN stage AS st ON st.id=x.stage_id
                WHERE x.public_id=?
                """,
                (snapshot_public_id,),
            ).fetchone()
        if row is None:
            raise PlanListError("extract.not_found", "snapshot 不存在", status=404)
        return snapshot_to_dict(row)

    def snapshot_file(self, snapshot_public_id: str, *, manifest: bool = False):
        snapshot = self.get_snapshot(snapshot_public_id)
        directory = (self.database.root / snapshot["path"]).resolve()
        root = self.database.exports.resolve()
        if root not in directory.parents:
            raise PlanListError("extract.path_invalid", "snapshot 路径非法", status=409)
        target = directory / ("manifest.json" if manifest else "snapshot.zip")
        if not target.is_file():
            raise PlanListError("extract.file_missing", "snapshot 文件不存在", status=404)
        return target

    def resolve_ref(self, ref: str) -> dict[str, Any]:
        parsed = parse_resource_ref(ref)
        with self.database.connection(readonly=True) as conn:
            if parsed["kind"] == "SPC":
                row = conn.execute(
                    "SELECT * FROM plan_space WHERE key=?",
                    (parsed["space_key"],),
                ).fetchone()
                if row is None:
                    raise PlanListError("ref.not_found", "ref 不存在", status=404)
                counts = conn.execute(
                    """
                    SELECT
                      (SELECT COUNT(*) FROM topic t
                       WHERE t.space_id=? AND t.archived_at IS NULL)
                        AS topic_count,
                      (SELECT COUNT(*) FROM entry e
                       JOIN topic_section ts ON ts.id=e.section_id
                       JOIN topic t ON t.id=ts.topic_id
                       WHERE t.space_id=? AND t.archived_at IS NULL
                         AND e.archived_at IS NULL) AS entry_count
                    """,
                    (row["id"], row["id"]),
                ).fetchone()
                return {
                    "type": "space",
                    "id": row["public_id"],
                    "ref": space_ref(row["key"]),
                    "canonical_ref": space_ref(row["key"]),
                    "title": row["name"],
                    "status": row["status"],
                    "topic_count": counts["topic_count"],
                    "entry_count": counts["entry_count"],
                }

            if parsed["kind"] == "STG":
                row = self._stage_by_keys(
                    conn, parsed["space_key"], parsed["stage_key"]
                )
                payload = stage_to_dict(row)
                return {
                    "type": "stage",
                    **payload,
                    "canonical_ref": payload["ref"],
                    "space_id": row["space_public_id"],
                    "parent_ref": payload["space_ref"],
                }

            if parsed["kind"] == "TOP":
                row = self._topic_by_keys(
                    conn, parsed["space_key"], parsed["topic_key"]
                )
                payload = topic_to_dict(row)
                created_stage = self._created_stage(
                    conn, int(row["space_id"]), int(row["created_revision"])
                )
                touched = self._touched_stages(
                    conn,
                    int(row["space_id"]),
                    "topic",
                    row["public_id"],
                )
                return {
                    "type": "topic",
                    **payload,
                    "canonical_ref": payload["ref"],
                    "space_id": row["space_public_id"],
                    "parent_ref": payload["space_ref"],
                    "created_stage_ref": (
                        stage_to_dict(created_stage)["ref"]
                        if created_stage is not None
                        else None
                    ),
                    "touched_stage_refs": [
                        stage_to_dict(stage)["ref"] for stage in touched
                    ],
                }

            row = self._entry_by_keys(
                conn,
                parsed["space_key"],
                parsed["topic_key"],
                parsed["section"],
                parsed["key"],
            )
            generated_codes = {}
            if row["section_role"] in {"G_TOPIC", "P_PROGRESS"}:
                topic_entries = conn.execute(
                    """
                    SELECT e.*, ts.role AS section_role
                    FROM entry e
                    JOIN topic_section ts ON ts.id=e.section_id
                    WHERE ts.topic_id=(
                        SELECT topic_id FROM topic_section WHERE id=?
                    ) AND e.archived_at IS NULL
                    """,
                    (row["section_id"],),
                ).fetchall()
                generated_codes = derive_generated_codes(topic_entries)
            payload = entry_to_dict(
                row,
                children_count=0,
                plan_code=generated_codes.get("plan_code", {}).get(int(row["id"])),
                argument_code=generated_codes.get("argument_code", {}).get(
                    int(row["id"])
                ),
                test_code=generated_codes.get("test_code", {}).get(int(row["id"])),
            )
            created_stage = self._created_stage(
                conn, int(row["space_id"]), int(row["created_revision"])
            )
            touched = self._touched_stages(
                conn,
                int(row["space_id"]),
                "entry",
                row["public_id"],
            )
            return {
                "type": "entry",
                **payload,
                "canonical_ref": payload["ref"],
                "space_id": row["space_public_id"],
                "topic_id": row["topic_public_id"],
                "created_stage_ref": (
                    stage_to_dict(created_stage)["ref"]
                    if created_stage is not None
                    else None
                ),
                "touched_stage_refs": [
                    stage_to_dict(stage)["ref"] for stage in touched
                ],
            }

    def light_index(
        self,
        space_ref_value: str,
        *,
        stage_ref_value: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        parsed_space = parse_resource_ref(space_ref_value)
        if parsed_space["kind"] != "SPC":
            raise PlanListError("index.space_ref_invalid", "space_ref 必须为 SPC:")
        limit = max(1, min(int(limit), 500))
        stage = None
        if stage_ref_value:
            parsed_stage = parse_resource_ref(stage_ref_value)
            if parsed_stage["kind"] != "STG":
                raise PlanListError(
                    "index.stage_ref_invalid", "stage_ref 必须为 STG:"
                )
            if parsed_stage["space_key"] != parsed_space["space_key"]:
                raise PlanListError(
                    "index.stage_ref_invalid",
                    "stage_ref 必须属于 space_ref",
                )
        with self.database.connection(readonly=True) as conn:
            space = conn.execute(
                "SELECT * FROM plan_space WHERE key=?",
                (parsed_space["space_key"],),
            ).fetchone()
            if space is None:
                raise PlanListError("ref.not_found", "space_ref 不存在", status=404)
            if stage_ref_value:
                stage = self._stage_by_keys(
                    conn,
                    parsed_space["space_key"],
                    parsed_stage["stage_key"],
                )
                touched_topics = self._touched_entity_ids(
                    conn,
                    int(space["id"]),
                    stage,
                    "topic",
                )
                touched_entries = self._touched_entity_ids(
                    conn,
                    int(space["id"]),
                    stage,
                    "entry",
                )
            else:
                touched_topics = None
                touched_entries = None

            topic_rows = conn.execute(
                """
                SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                       o.public_id AS origin_topic_public_id
                FROM topic t
                JOIN plan_space s ON s.id=t.space_id
                LEFT JOIN topic o ON o.id=t.origin_topic_id
                WHERE t.space_id=? AND t.archived_at IS NULL
                ORDER BY t.sort_key, t.public_id
                """,
                (space["id"],),
            ).fetchall()
            entry_rows = conn.execute(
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
                WHERE t.space_id=? AND t.archived_at IS NULL
                  AND e.archived_at IS NULL
                ORDER BY t.sort_key, ts.role, e.sort_key, e.public_id
                """,
                (space["id"],),
            ).fetchall()
            generated_codes = derive_generated_codes(entry_rows)

        topics = []
        stage_topic_public_ids = (
            set(touched_topics) if touched_topics is not None else None
        )
        if stage_topic_public_ids is not None and touched_entries is not None:
            stage_topic_public_ids.update(
                str(row["topic_public_id"])
                for row in entry_rows
                if str(row["public_id"]) in touched_entries
            )
        for row in topic_rows:
            if (
                stage_topic_public_ids is not None
                and row["public_id"] not in stage_topic_public_ids
            ):
                continue
            payload = topic_to_dict(row)
            topics.append(
                {
                    "id": payload["id"],
                    "ref": payload["ref"],
                    "title": payload["title"],
                    "status": payload["status"],
                }
            )
        entries = []
        for row in entry_rows:
            if touched_entries is not None and row["public_id"] not in touched_entries:
                continue
            payload = entry_to_dict(
                row,
                children_count=0,
                plan_code=generated_codes["plan_code"].get(int(row["id"])),
                argument_code=generated_codes["argument_code"].get(int(row["id"])),
                test_code=generated_codes["test_code"].get(int(row["id"])),
            )
            entries.append(
                {
                    "id": payload["id"],
                    "ref": payload["ref"],
                    "title": payload["title"],
                    "status": payload["status"],
                    "type": payload["type"],
                    "code": payload["code"],
                    "section": payload["section"],
                    "topic_ref": payload["topic_ref"],
                    "parent_ref": payload["parent_ref"],
                }
            )
        return {
            "space_ref": space_ref(space["key"]),
            "stage_ref": stage_to_dict(stage)["ref"] if stage is not None else None,
            "topics": topics[:limit],
            "entries": entries[:limit],
            "total_topics": len(topics),
            "total_entries": len(entries),
            "limit": limit,
            "truncated": len(topics) > limit or len(entries) > limit,
        }

    @staticmethod
    def _stage_by_keys(
        conn: sqlite3.Connection, space_key: str, stage_key: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT st.*, s.public_id AS space_public_id, s.key AS space_key,
                   sn.public_id AS sealed_snapshot_public_id
            FROM stage st
            JOIN plan_space s ON s.id=st.space_id
            LEFT JOIN snapshot sn ON sn.id=st.sealed_snapshot_id
            WHERE s.key=? AND st.key=?
            """,
            (space_key, stage_key),
        ).fetchone()
        if row is None:
            raise PlanListError("ref.not_found", "stage ref 不存在", status=404)
        return row

    @staticmethod
    def _topic_by_keys(
        conn: sqlite3.Connection, space_key: str, topic_key: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                   o.public_id AS origin_topic_public_id
            FROM topic t
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN topic o ON o.id=t.origin_topic_id
            WHERE s.key=? AND t.key=?
            """,
            (space_key, topic_key),
        ).fetchone()
        if row is None:
            raise PlanListError("ref.not_found", "topic ref 不存在", status=404)
        return row

    @staticmethod
    def _entry_by_keys(
        conn: sqlite3.Connection,
        space_key: str,
        topic_key: str,
        section: str,
        entry_key: str,
    ) -> sqlite3.Row:
        role = {
            "C": "C_STATE",
            "G": "G_TOPIC",
            "P": "P_PROGRESS",
        }[section]
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                   t.key AS topic_key, t.title AS topic_title, t.space_id AS space_id,
                   s.public_id AS space_public_id, s.key AS space_key,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry e
            JOIN topic_section ts ON ts.id=e.section_id
            JOIN topic t ON t.id=ts.topic_id
            JOIN plan_space s ON s.id=t.space_id
            LEFT JOIN entry p ON p.id=e.parent_id
            LEFT JOIN entry o ON o.id=e.origin_entry_id
            WHERE s.key=? AND t.key=? AND ts.role=? AND e.key=?
            """,
            (space_key, topic_key, role, entry_key),
        ).fetchone()
        if row is None:
            raise PlanListError("ref.not_found", "entry ref 不存在", status=404)
        return row

    @staticmethod
    def _created_stage(
        conn: sqlite3.Connection, space_id: int, revision: int
    ) -> sqlite3.Row | None:
        return conn.execute(
            """
            SELECT st.*, s.key AS space_key
            FROM stage st
            JOIN plan_space s ON s.id=st.space_id
            WHERE st.space_id=?
              AND st.opened_revision<=?
              AND (st.sealed_revision IS NULL OR st.sealed_revision>=?)
            ORDER BY st.sequence ASC
            LIMIT 1
            """,
            (space_id, revision, revision),
        ).fetchone()

    def _touched_stages(
        self,
        conn: sqlite3.Connection,
        space_id: int,
        entity_type: str,
        entity_public_id: str,
    ) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT st.*, s.key AS space_key
            FROM stage st
            JOIN plan_space s ON s.id=st.space_id
            WHERE st.space_id=?
              AND EXISTS (
                SELECT 1 FROM change_event ev
                WHERE ev.space_id=st.space_id
                  AND ev.entity_type=?
                  AND ev.entity_id=?
                  AND ev.revision>=st.opened_revision
                  AND (
                    st.sealed_revision IS NULL
                    OR ev.revision<=st.sealed_revision
                  )
              )
            ORDER BY st.sequence
            """,
            (space_id, entity_type, entity_public_id),
        ).fetchall()

    @staticmethod
    def _touched_entity_ids(
        conn: sqlite3.Connection,
        space_id: int,
        stage: sqlite3.Row,
        entity_type: str,
    ) -> set[str]:
        rows = conn.execute(
            """
            SELECT DISTINCT entity_id
            FROM change_event
            WHERE space_id=?
              AND entity_type=?
              AND revision>=?
              AND (? IS NULL OR revision<=?)
            """,
            (
                space_id,
                entity_type,
                stage["opened_revision"],
                stage["sealed_revision"],
                stage["sealed_revision"],
            ),
        ).fetchall()
        return {str(row["entity_id"]) for row in rows}

    @staticmethod
    def _extensions_map(
        conn: sqlite3.Connection, entry_ids: list[int]
    ) -> dict[int, dict[str, dict[str, Any]]]:
        if not entry_ids:
            return {}
        rows = conn.execute(
            """
            SELECT entry_id, namespace, schema_version, payload_json
            FROM entry_extension
            WHERE entry_id IN (SELECT value FROM json_each(?))
            ORDER BY entry_id, namespace
            """,
            (json.dumps(entry_ids),),
        ).fetchall()
        result: dict[int, dict[str, dict[str, Any]]] = {}
        for row in rows:
            result.setdefault(int(row["entry_id"]), {})[row["namespace"]] = {
                "schema_version": row["schema_version"],
                "payload": json.loads(row["payload_json"]),
            }
        return result

    def structure_errors(self, conn: sqlite3.Connection, space_id: int) -> list[str]:
        return self._structure_errors(conn, space_id)

    def structure_report(self) -> dict[str, Any]:
        with self.database.connection(readonly=True) as conn:
            spaces_checked = int(
                conn.execute("SELECT COUNT(*) FROM plan_space").fetchone()[0]
            )
            refs_checked = sum(
                int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("plan_space", "stage", "topic", "entry")
            )
            related_refs_checked, _related_errors = self._related_refs_check(
                conn,
                None,
            )
            errors = self._structure_errors(
                conn,
                None,
                related_result=(related_refs_checked, _related_errors),
            )
        return {
            "ok": not errors,
            "spaces_checked": spaces_checked,
            "refs_checked": refs_checked,
            "related_refs_checked": related_refs_checked,
            "errors": errors,
        }

    def _structure_errors(
        self,
        conn: sqlite3.Connection,
        space_id: int | None,
        *,
        related_result: tuple[int, list[str]] | None = None,
    ) -> list[str]:
        errors: list[str] = []
        for table in ("plan_space", "stage", "topic", "entry"):
            for row in conn.execute(
                f"SELECT public_id, key FROM {table}"
            ).fetchall():
                try:
                    validate_resource_key(row["key"])
                except PlanListError:
                    errors.append(
                        f"{table} 缺少合法 key: {row['public_id']}"
                    )
        foreign = conn.execute("PRAGMA foreign_key_check").fetchall()
        if foreign:
            errors.append(f"foreign_key_check 失败: {len(foreign)} 项")
        _related_count, related_errors = (
            related_result
            if related_result is not None
            else self._related_refs_check(conn, space_id)
        )
        errors.extend(related_errors)
        if space_id is None:
            topics = conn.execute(
                "SELECT id, public_id FROM topic"
            ).fetchall()
        else:
            topics = conn.execute(
                "SELECT id, public_id FROM topic WHERE space_id=?", (space_id,)
            ).fetchall()
        for topic in topics:
            roles = [
                str(row[0])
                for row in conn.execute(
                    "SELECT role FROM topic_section WHERE topic_id=? ORDER BY role",
                    (topic["id"],),
                )
            ]
            if sorted(roles) != sorted(SECTION_ROLES):
                errors.append(f"topic section 不完整: {topic['public_id']}")
            focus = conn.execute(
                """
                SELECT ts.focus_entry_id, fe.public_id AS focus_public_id,
                       fe.archived_at AS focus_archived_at,
                       fts.topic_id AS focus_topic_id,
                       fts.role AS focus_section_role,
                       fe.entry_type AS focus_entry_type
                FROM topic_section AS ts
                LEFT JOIN entry AS fe ON fe.id=ts.focus_entry_id
                LEFT JOIN topic_section AS fts ON fts.id=fe.section_id
                WHERE ts.topic_id=? AND ts.role='C_STATE'
                """,
                (topic["id"],),
            ).fetchone()
            if focus is not None and focus["focus_entry_id"] is not None:
                if focus["focus_public_id"] is None:
                    errors.append(
                        f"C 焦点目标不存在: {topic['public_id']}"
                    )
                else:
                    if int(focus["focus_topic_id"]) != int(topic["id"]):
                        errors.append(
                            f"C 焦点跨 Topic: {focus['focus_public_id']}"
                        )
                    if focus["focus_section_role"] not in {
                        "G_TOPIC",
                        "P_PROGRESS",
                    }:
                        errors.append(
                            f"C 焦点 Section 非法: {focus['focus_public_id']}"
                        )
                    if focus["focus_entry_type"] not in {
                        "task",
                        "argument",
                        "test",
                    }:
                        errors.append(
                            f"C 焦点 Entry type 非法: {focus['focus_public_id']}"
                        )
                    if focus["focus_archived_at"] is not None:
                        errors.append(
                            f"C 焦点指向已归档 Entry: {focus['focus_public_id']}"
                        )
        if space_id is None:
            rows = conn.execute(
                """
                SELECT e.id, e.public_id, e.parent_id, e.section_id,
                       e.entry_type, ts.role AS section_role
                FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT e.id, e.public_id, e.parent_id, e.section_id,
                       e.entry_type, ts.role AS section_role
                FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                JOIN topic t ON t.id=ts.topic_id
                WHERE t.space_id=?
                """,
                (space_id,),
            ).fetchall()
        by_id = {int(row["id"]): row for row in rows}
        for row in rows:
            parent_id = row["parent_id"]
            role = row["section_role"]
            section = SECTION_CODE_BY_ROLE[role]
            parent = by_id.get(int(parent_id)) if parent_id is not None else None
            if role == "C_STATE" and parent_id is not None:
                errors.append(f"C 不允许父子层级: {row['public_id']}")
            if role == "C_STATE" and row["entry_type"] != "note":
                errors.append(f"C 条目类型非法: {row['public_id']}")
            if role in {"G_TOPIC", "P_PROGRESS"}:
                if parent_id is None and row["entry_type"] != "task":
                    errors.append(
                        f"{section} 根条目必须是 task: {row['public_id']}"
                    )
                if parent_id is not None:
                    allowed = (
                        parent is not None
                        and (
                            (
                                parent["entry_type"] == "task"
                                and row["entry_type"] in {"task", "argument", "test"}
                            )
                            or (
                                parent["entry_type"] == "argument"
                                and row["entry_type"] == "test"
                            )
                            or (
                                parent["entry_type"] == "test"
                                and row["entry_type"] == "test"
                            )
                        )
                    )
                    if not allowed:
                        errors.append(
                            f"{section} 条目父类型非法: {row['public_id']}"
                        )
            if parent_id is not None:
                if parent is None or parent["section_id"] != row["section_id"]:
                    errors.append(f"entry parent/section 不一致: {row['public_id']}")
            seen = {int(row["id"])}
            cursor = row["parent_id"]
            while cursor is not None:
                if int(cursor) in seen:
                    errors.append(f"entry parent cycle: {row['public_id']}")
                    break
                seen.add(int(cursor))
                parent = by_id.get(int(cursor))
                cursor = parent["parent_id"] if parent is not None else None
        return errors

    @staticmethod
    def _related_refs_check(
        conn: sqlite3.Connection,
        space_id: int | None,
    ) -> tuple[int, list[str]]:
        if space_id is None:
            rows = conn.execute(
                """
                SELECT e.public_id, e.content_json
                FROM entry e
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT e.public_id, e.content_json
                FROM entry e
                JOIN topic_section ts ON ts.id=e.section_id
                JOIN topic t ON t.id=ts.topic_id
                WHERE t.space_id=?
                """,
                (space_id,),
            ).fetchall()
        checked = 0
        errors: list[str] = []
        for row in rows:
            content = json.loads(row["content_json"])
            try:
                refs = validate_related_refs(content.get("related_refs", []))
            except PlanListError as error:
                errors.append(
                    f"entry.related_refs 非法: {row['public_id']}: {error.message}"
                )
                continue
            for ref in refs:
                if not ref.startswith(("SPC:", "STG:", "TOP:", "ENT:")):
                    continue
                checked += 1
                try:
                    exists = resource_ref_exists(conn, ref)
                except PlanListError as error:
                    errors.append(
                        f"entry.related_refs 非法: {row['public_id']}: {ref}: {error.message}"
                    )
                    continue
                if not exists:
                    errors.append(
                        f"entry.related_refs 目标不存在: {row['public_id']}: {ref}"
                    )
        return checked, errors

    @staticmethod
    def _space_row(
        conn: sqlite3.Connection,
        public_id: str,
        *,
        allow_archived: bool,
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM plan_space WHERE public_id=?", (public_id,)
        ).fetchone()
        if row is None:
            raise PlanListError("space.not_found", "Plan Space 不存在", status=404)
        if not allow_archived and row["status"] == "archived":
            raise PlanListError("space.archived", "Plan Space 已归档", status=409)
        return row

    @staticmethod
    def _stage_rows(conn: sqlite3.Connection, space_id: int) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT st.*, s.key AS space_key,
                   sn.public_id AS sealed_snapshot_public_id
            FROM stage AS st
            JOIN plan_space AS s ON s.id=st.space_id
            LEFT JOIN snapshot AS sn ON sn.id=st.sealed_snapshot_id
            WHERE st.space_id=?
            ORDER BY st.sequence DESC
            """,
            (space_id,),
        ).fetchall()

    @staticmethod
    def _topic_row(
        conn: sqlite3.Connection, space_id: int, public_id: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                   o.public_id AS origin_topic_public_id
            FROM topic AS t
            JOIN plan_space AS s ON s.id=t.space_id
            LEFT JOIN topic AS o ON o.id=t.origin_topic_id
            WHERE t.space_id=? AND t.public_id=?
            """,
            (space_id, public_id),
        ).fetchone()
        if row is None:
            raise PlanListError("topic.not_found", "Topic 不存在", status=404)
        return row

    @staticmethod
    def _entry_row(
        conn: sqlite3.Connection, space_id: int, public_id: str
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT e.*, ts.role AS section_role, t.public_id AS topic_public_id,
                   t.key AS topic_key, s.key AS space_key,
                   t.title AS topic_title,
                   p.public_id AS parent_public_id, p.key AS parent_key,
                   o.public_id AS origin_entry_public_id
            FROM entry AS e
            JOIN topic_section AS ts ON ts.id=e.section_id
            JOIN topic AS t ON t.id=ts.topic_id
            JOIN plan_space AS s ON s.id=t.space_id
            LEFT JOIN entry AS p ON p.id=e.parent_id
            LEFT JOIN entry AS o ON o.id=e.origin_entry_id
            WHERE t.space_id=? AND e.public_id=?
            """,
            (space_id, public_id),
        ).fetchone()
        if row is None:
            raise PlanListError("entry.not_found", "Entry 不存在", status=404)
        return row

    def _history_rows(
        self,
        conn: sqlite3.Connection, space_id: int, entry_public_id: str
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT * FROM change_event
            WHERE space_id=? AND entity_type='entry' AND entity_id=?
            ORDER BY revision, event_sequence
            """,
            (space_id, entry_public_id),
        ).fetchall()
        return [
            {
                "revision": row["revision"],
                "event_sequence": row["event_sequence"],
                "action": row["action"],
                "request_id": row["request_id"],
                "before": (
                    self._public_event_state(json.loads(row["before_json"]))
                    if row["before_json"]
                    else None
                ),
                "after": (
                    self._public_event_state(json.loads(row["after_json"]))
                    if row["after_json"]
                    else None
                ),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    @staticmethod
    def _public_event_state(value: dict[str, Any]) -> dict[str, Any]:
        return {
            key: item
            for key, item in value.items()
            if not key.startswith("_")
        }
