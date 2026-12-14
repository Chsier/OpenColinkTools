"""Historical state replay and physical Space fork cloning."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .models import (
    CONTENT_SCHEMA_VERSION,
    SECTION_ROLE_BY_CODE,
    SECTION_ROLES,
    PlanListError,
    new_public_id,
    now_iso,
)


def state_at_revision(
    conn: sqlite3.Connection, source_space_id: int, revision: int
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
]:
    events = conn.execute(
        """
        SELECT * FROM change_event
        WHERE space_id=? AND revision<=?
          AND entity_type IN ('topic', 'entry', 'relation')
        ORDER BY revision, event_sequence
        """,
        (source_space_id, revision),
    ).fetchall()
    topics: dict[str, dict[str, Any]] = {}
    entries: dict[str, dict[str, Any]] = {}
    relations: dict[str, dict[str, Any]] = {}
    for event in events:
        after = json.loads(event["after_json"]) if event["after_json"] else None
        before = json.loads(event["before_json"]) if event["before_json"] else None
        entity_type = event["entity_type"]
        target = topics if entity_type == "topic" else entries
        if entity_type in {"topic", "entry"}:
            if event["action"] in {
                "create",
                "update",
                "move",
                "reorder",
                "archive",
                "focus",
            }:
                if after is None:
                    raise PlanListError(
                        "space.fork_history_incomplete",
                        f"revision {revision} 的 {entity_type} 事件缺少 after 状态",
                        status=409,
                    )
                target[event["entity_id"]] = after
            continue
        key = relation_key(after or before)
        if key is None:
            continue
        if event["action"] == "remove":
            relations.pop(key, None)
        elif event["action"] == "create":
            if after is None:
                raise PlanListError(
                    "space.fork_history_incomplete",
                    f"revision {revision} 的 relation 事件缺少 after 状态",
                    status=409,
                )
            relations[key] = after
    return topics, entries, relations


def relation_key(value: dict[str, Any] | None) -> str | None:
    if value is None:
        return None
    return "|".join(
        (
            str(value["from_entry_id"]),
            str(value["relation_type"]),
            str(value["to_entry_id"]),
        )
    )


def clone_state(
    conn: sqlite3.Connection,
    *,
    target_space_id: int,
    revision: int,
    state: tuple[
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
    ],
) -> dict[str, int]:
    topics, entries, relations = state
    now = now_iso()
    topic_internal: dict[str, int] = {}
    section_internal: dict[tuple[str, str], int] = {}
    entry_internal: dict[str, int] = {}

    for public_id in sorted(topics):
        data = topics[public_id]
        key = data.get("key") or conn.execute(
            "SELECT key FROM topic WHERE public_id=?",
            (public_id,),
        ).fetchone()["key"]
        cur = conn.execute(
            """
            INSERT INTO topic(
                public_id, space_id, key, title, status, sort_key,
                created_revision, updated_revision, created_at, updated_at,
                archived_at, origin_topic_id
            ) VALUES(?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?)
            """,
            (
                new_public_id("topic"),
                target_space_id,
                key,
                data["title"],
                data["status"],
                data.get("sort_key", "00000000000000000010"),
                data.get("created_at", now),
                data.get("updated_at", now),
                data.get("archived_at"),
                data.get("_origin_internal_id") or data.get("_internal_id"),
            ),
        )
        topic_id = int(cur.lastrowid)
        topic_internal[public_id] = topic_id
        for role in SECTION_ROLES:
            cursor = conn.execute(
                """
                INSERT INTO topic_section(public_id, topic_id, role, created_at)
                VALUES(?, ?, ?, ?)
                """,
                (new_public_id("sec"), topic_id, role, now),
            )
            section_internal[(public_id, role)] = int(cursor.lastrowid)

    for public_id in sorted(entries):
        data = entries[public_id]
        key = data.get("key") or conn.execute(
            "SELECT key FROM entry WHERE public_id=?",
            (public_id,),
        ).fetchone()["key"]
        topic_public = str(data["topic_id"])
        role = str(
            data.get("_section_role")
            or SECTION_ROLE_BY_CODE[str(data["section"])]
        )
        section_id = section_internal.get((topic_public, role))
        if section_id is None:
            raise PlanListError(
                "space.fork_history_incomplete",
                f"fork 状态缺少 section: {topic_public}/{role}",
                status=409,
            )
        content = dict(data.get("content", {}))
        extensions = content.pop("extensions", {})
        cur = conn.execute(
            """
            INSERT INTO entry(
                public_id, section_id, key, parent_id, entry_type, status, title,
                content_json, content_schema_version, sort_key,
                created_revision, updated_revision, created_at, updated_at,
                archived_at, origin_entry_id
            ) VALUES(?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?)
            """,
            (
                new_public_id("entry"),
                section_id,
                key,
                data.get("_entry_type") or data["type"],
                data["status"],
                data["title"],
                json.dumps(content, ensure_ascii=False, sort_keys=True),
                CONTENT_SCHEMA_VERSION,
                data.get("_sort_key", "00000000000000000010"),
                data.get("created_at", now),
                data.get("updated_at", now),
                data.get("archived_at"),
                data.get("_origin_internal_id") or data.get("_internal_id"),
            ),
        )
        entry_id = int(cur.lastrowid)
        entry_internal[public_id] = entry_id
        for namespace, package in extensions.items():
            conn.execute(
                """
                INSERT INTO entry_extension(
                    entry_id, namespace, schema_version, payload_json,
                    created_revision, updated_revision, created_at, updated_at
                ) VALUES(?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (
                    entry_id,
                    namespace,
                    int(package["schema_version"]),
                    json.dumps(
                        package.get("payload", {}),
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    data.get("created_at", now),
                    data.get("updated_at", now),
                ),
            )

    for public_id, data in entries.items():
        parent_public = data.get("parent_id")
        if not parent_public:
            continue
        parent_id = entry_internal.get(str(parent_public))
        if parent_id is None:
            raise PlanListError(
                "space.fork_history_incomplete",
                f"fork 状态缺少 parent: {parent_public}",
                status=409,
            )
        conn.execute(
            "UPDATE entry SET parent_id=? WHERE id=?",
            (parent_id, entry_internal[public_id]),
        )

    for topic_public_id, data in topics.items():
        focus_public_id = data.get("focus_entry_id")
        if not focus_public_id:
            continue
        focus_internal_id = entry_internal.get(str(focus_public_id))
        if focus_internal_id is None:
            raise PlanListError(
                "space.fork_history_incomplete",
                f"fork 状态缺少焦点 Entry: {focus_public_id}",
                status=409,
            )
        section_id = section_internal.get((topic_public_id, "C_STATE"))
        if section_id is None:
            raise PlanListError(
                "space.fork_history_incomplete",
                f"fork 状态缺少 C Section: {topic_public_id}",
                status=409,
            )
        conn.execute(
            "UPDATE topic_section SET focus_entry_id=? WHERE id=?",
            (focus_internal_id, section_id),
        )

    for data in relations.values():
        from_id = entry_internal.get(str(data["from_entry_id"]))
        to_id = entry_internal.get(str(data["to_entry_id"]))
        if from_id is None or to_id is None:
            raise PlanListError(
                "space.fork_history_incomplete",
                "fork 状态中的 relation 端点不存在",
                status=409,
            )
        conn.execute(
            """
            INSERT INTO entry_relation(
                public_id, from_entry_id, to_entry_id, relation_type, created_at
            ) VALUES(?, ?, ?, ?, ?)
            """,
            (
                new_public_id("rel"),
                from_id,
                to_id,
                data["relation_type"],
                data.get("created_at", now),
            ),
        )
    return {
        "topic_count": len(topics),
        "entry_count": len(entries),
        "relation_count": len(relations),
    }
