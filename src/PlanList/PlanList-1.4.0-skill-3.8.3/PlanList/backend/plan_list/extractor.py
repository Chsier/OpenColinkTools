"""Stable DTO conversion and complete, reproducible snapshot extraction."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path
from typing import Any

from .models import (
    SCHEMA_VERSION,
    SECTION_BY_ROLE,
    SECTION_CODE_BY_ROLE,
    SECTION_ROLES,
    PlanListError,
    canonical_json,
    derive_generated_codes,
    entry_ref,
    new_public_id,
    now_iso,
    sha256_bytes,
    space_ref,
    stage_ref,
    topic_ref,
)


def space_to_dict(
    row: sqlite3.Row, *, fork_public_id: str | None = None
) -> dict[str, Any]:
    return {
        "id": row["public_id"],
        "key": row["key"],
        "ref": space_ref(row["key"]),
        "name": row["name"],
        "status": row["status"],
        "revision": row["head_revision"],
        "forked_from": (
            {
                "space_id": fork_public_id,
                "revision": row["forked_from_revision"],
            }
            if row["forked_from_space_id"] is not None
            else None
        ),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "archived_at": row["archived_at"],
    }


def stage_to_dict(
    row: sqlite3.Row | dict[str, Any],
    *,
    space_key: str | None = None,
) -> dict[str, Any]:
    if isinstance(row, dict):
        get = row.get
    else:
        keys = set(row.keys())

        def get(key: str, default=None):
            return row[key] if key in keys else default

    resolved_space_key = space_key or get("space_key")
    key = get("key")
    return {
        "id": get("public_id"),
        "key": key,
        "ref": (
            stage_ref(str(resolved_space_key), str(key))
            if resolved_space_key and key
            else None
        ),
        "space_ref": (
            space_ref(str(resolved_space_key))
            if resolved_space_key
            else None
        ),
        "sequence": get("sequence"),
        "name": get("name"),
        "status": get("status"),
        "opened_revision": get("opened_revision"),
        "sealed_revision": get("sealed_revision"),
        "sealed_snapshot_id": get("sealed_snapshot_public_id"),
        "created_at": get("created_at"),
        "sealed_at": get("sealed_at"),
    }


def topic_to_dict(
    row: sqlite3.Row,
    *,
    space_key: str | None = None,
) -> dict[str, Any]:
    resolved_space_key = space_key or row["space_key"]
    return {
        "id": row["public_id"],
        "key": row["key"],
        "ref": topic_ref(str(resolved_space_key), row["key"]),
        "space_ref": space_ref(str(resolved_space_key)),
        "space_id": row["space_public_id"],
        "title": row["title"],
        "status": row["status"],
        "created_revision": row["created_revision"],
        "updated_revision": row["updated_revision"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "archived_at": row["archived_at"],
        "origin_topic_id": row["origin_topic_public_id"],
    }


def section_to_dict(
    row: sqlite3.Row,
    *,
    focus: dict[str, Any] | None = None,
) -> dict[str, Any]:
    definition = SECTION_BY_ROLE[row["role"]]
    return {
        "id": row["public_id"],
        "topic_id": row["topic_public_id"],
        "section": SECTION_CODE_BY_ROLE[row["role"]],
        "title": definition.title,
        "purpose": definition.purpose,
        "types": sorted(definition.entry_types),
        "focus": focus,
    }


def section_focus_to_dict(
    row: sqlite3.Row,
    generated_codes: dict[str, dict[int, str]],
) -> dict[str, Any] | None:
    focus_id = row["focus_entry_id"]
    if focus_id is None:
        return None
    if row["focus_entry_public_id"] is None:
        return None
    internal_id = int(focus_id)
    role = row["focus_section_role"]
    code = (
        generated_codes.get("test_code", {}).get(internal_id)
        or generated_codes.get("argument_code", {}).get(internal_id)
        or generated_codes.get("plan_code", {}).get(internal_id)
    )
    return {
        "entry_id": row["focus_entry_public_id"],
        "ref": entry_ref(
            str(row["focus_space_key"]),
            str(row["focus_topic_key"]),
            str(role),
            str(row["focus_entry_key"]),
        ),
        "code": code,
        "section": SECTION_CODE_BY_ROLE[str(role)],
        "type": row["focus_entry_type"],
        "status": row["focus_entry_status"],
        "title": row["focus_entry_title"],
        "archived": row["focus_entry_archived_at"] is not None,
    }


def entry_to_dict(
    row: sqlite3.Row,
    *,
    children_count: int | None = None,
    context_only: bool = False,
    extensions: dict[str, Any] | None = None,
    plan_code: str | None = None,
    argument_code: str | None = None,
    test_code: str | None = None,
) -> dict[str, Any]:
    content = json.loads(row["content_json"])
    content["extensions"] = extensions or {}
    content["related_refs"] = content.get("related_refs", [])
    resolved_space_key = row["space_key"]
    resolved_topic_key = row["topic_key"]
    payload = {
        "id": row["public_id"],
        "key": row["key"],
        "ref": entry_ref(
            str(resolved_space_key),
            str(resolved_topic_key),
            str(row["section_role"]),
            str(row["key"]),
        ),
        "space_ref": space_ref(str(resolved_space_key)),
        "topic_ref": topic_ref(
            str(resolved_space_key),
            str(resolved_topic_key),
        ),
        "parent_ref": (
            entry_ref(
                str(resolved_space_key),
                str(resolved_topic_key),
                str(row["section_role"]),
                str(row["parent_key"]),
            )
            if row["parent_key"]
            else None
        ),
        "topic_id": row["topic_public_id"],
        "section": SECTION_CODE_BY_ROLE[row["section_role"]],
        "parent_id": row["parent_public_id"],
        "type": row["entry_type"],
        "code": test_code or argument_code or plan_code,
        "status": row["status"],
        "title": row["title"],
        "content": content,
        "created_revision": row["created_revision"],
        "updated_revision": row["updated_revision"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "archived_at": row["archived_at"],
        "origin_entry_id": row["origin_entry_public_id"],
        "context_only": context_only,
    }
    if children_count is not None:
        payload["children_count"] = children_count
        payload["has_children"] = children_count > 0
    return payload


def relation_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["public_id"],
        "from_entry_id": row["from_public_id"],
        "from_ref": row["from_ref"],
        "to_entry_id": row["to_public_id"],
        "to_ref": row["to_ref"],
        "relation_type": row["relation_type"],
        "created_at": row["created_at"],
    }


def snapshot_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    space_key = row["space_key"]
    stage_key = row["stage_key"] if "stage_key" in row.keys() else None
    return {
        "id": row["public_id"],
        "space_ref": space_ref(str(space_key)),
        "stage_ref": (
            stage_ref(str(space_key), str(stage_key))
            if stage_key
            else None
        ),
        "space_id": row["space_public_id"],
        "stage_id": row["stage_public_id"],
        "scope": row["scope_type"],
        "revision": row["revision"],
        "format": row["format"],
        "filters": json.loads(row["filters_json"]),
        "path": row["path"],
        "content_sha256": row["content_sha256"],
        "file_sha256": row["file_sha256"],
        "topic_count": row["topic_count"],
        "entry_count": row["entry_count"],
        "relation_count": row["relation_count"],
        "created_at": row["created_at"],
    }


class Extractor:
    def __init__(self, database) -> None:
        self.database = database

    def export(
        self,
        conn: sqlite3.Connection,
        *,
        space_row: sqlite3.Row,
        revision: int,
        scope_type: str,
        filters: dict[str, Any],
        public_filters: dict[str, Any],
        stage_row: sqlite3.Row | dict[str, Any] | None = None,
        stage_public_id: str | None = None,
        fork_public_id: str | None = None,
        format: str = "jsonl",
        topic_public_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if scope_type not in {"space", "stage", "subtree", "query"}:
            raise PlanListError("extract.scope_invalid", "无效的提取 scope")
        if format not in {"json", "jsonl"}:
            raise PlanListError("extract.format_invalid", "format 必须是 json/jsonl")
        if scope_type == "stage" and stage_row is None:
            raise PlanListError("extract.scope_invalid", "stage extraction 缺少 stage")
        if scope_type == "subtree" and not (
            filters.get("topic_id") or filters.get("root_entry_id")
        ):
            raise PlanListError(
                "extract.scope_invalid",
                "subtree extraction 需要 topic_id 或 root_entry_id",
            )

        topics, sections, entries, relations = self._read_scope(
            conn,
            space_row["id"],
            scope_type=scope_type,
            filters=filters,
            topic_public_ids=topic_public_ids,
        )
        stable_content = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": self.database.workspace_id(),
            "space": space_to_dict(space_row, fork_public_id=fork_public_id),
            "stage": (
                stage_to_dict(stage_row, space_key=space_row["key"])
                if stage_row is not None
                else (
                    {"id": stage_public_id, "status": "sealed"}
                    if stage_public_id
                    else None
                )
            ),
            "scope": scope_type,
            "revision": revision,
            "filters": public_filters,
            "topics": topics,
            "sections": sections,
            "entries": entries,
            "relations": relations,
        }
        content_bytes = canonical_json(stable_content).encode("utf-8")
        content_sha256 = sha256_bytes(content_bytes)
        snapshot_public_id = new_public_id("ext")
        generated_at = now_iso()
        target = self.database.exports / snapshot_public_id
        temporary = self.database.exports / f".{snapshot_public_id}.tmp"
        if temporary.exists():
            shutil.rmtree(temporary)
        temporary.mkdir(parents=True)
        try:
            file_hashes = self._write_files(
                temporary,
                stable_content,
                format=format,
                snapshot_id=snapshot_public_id,
                generated_at=generated_at,
                content_sha256=content_sha256,
            )
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "extraction_id": snapshot_public_id,
                "generated_at": generated_at,
                **stable_content,
                "manifest": {
                    "topic_count": len(topics),
                    "entry_count": len(entries),
                    "relation_count": len(relations),
                    "content_sha256": content_sha256,
                    "file_sha256": file_hashes,
                },
            }
            (temporary / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            self._write_zip(temporary)
            self._publish_directory(temporary, target)
        except BaseException:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        return {
            "id": snapshot_public_id,
            "path": str(target),
            "content_sha256": content_sha256,
            "file_sha256": file_hashes,
            "topic_count": len(topics),
            "entry_count": len(entries),
            "relation_count": len(relations),
        }

    def _read_scope(
        self,
        conn: sqlite3.Connection,
        space_id: int,
        *,
        scope_type: str,
        filters: dict[str, Any],
        topic_public_ids: list[str] | None = None,
    ) -> tuple[
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[dict[str, Any]],
    ]:
        topic_rows = conn.execute(
            """
            SELECT t.*, s.public_id AS space_public_id, s.key AS space_key,
                   o.public_id AS origin_topic_public_id
            FROM topic AS t
            JOIN plan_space AS s ON s.id=t.space_id
            LEFT JOIN topic AS o ON o.id=t.origin_topic_id
            WHERE t.space_id=?
            ORDER BY t.sort_key, t.public_id
            """,
            (space_id,),
        ).fetchall()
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
            WHERE t.space_id=?
            """,
            (space_id,),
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
            WHERE t.space_id=?
            ORDER BY t.sort_key, ts.role, e.sort_key, e.public_id
            """,
            (space_id,),
        ).fetchall()
        topics_by_internal = {int(row["id"]): row for row in topic_rows}
        topics_by_public = {str(row["public_id"]): row for row in topic_rows}
        entries_by_internal = {int(row["id"]): row for row in entry_rows}
        entries_by_public = {str(row["public_id"]): row for row in entry_rows}
        extensions_map = self._extensions_map(
            conn, [int(row["id"]) for row in entry_rows]
        )
        children: dict[int | None, list[sqlite3.Row]] = {}
        for row in entry_rows:
            children.setdefault(row["parent_id"], []).append(row)

        topic_filter = filters.get("topic_id")
        allowed_topics: set[int] | None = None
        if topic_public_ids is not None:
            allowed_topics = set()
            for public_id in topic_public_ids:
                topic = topics_by_public.get(str(public_id))
                if topic is None:
                    raise PlanListError(
                        "topic.not_found",
                        f"Topic 不存在: {public_id}",
                        status=404,
                    )
                allowed_topics.add(int(topic["id"]))
        if topic_filter:
            topic = topics_by_public.get(str(topic_filter))
            if topic is None:
                raise PlanListError("topic.not_found", "topic 不存在", status=404)
            topic_id = int(topic["id"])
            if allowed_topics is None:
                allowed_topics = {topic_id}
            elif topic_id in allowed_topics:
                allowed_topics = {topic_id}
            else:
                allowed_topics = set()

        selected_ids: set[int]
        matched_ids: set[int]
        if scope_type == "subtree" and filters.get("root_entry_id"):
            root = entries_by_public.get(str(filters["root_entry_id"]))
            if root is None:
                raise PlanListError("entry.not_found", "subtree root 不存在", status=404)
            selected_ids: set[int] = set()
            stack = [root]
            while stack:
                current = stack.pop()
                current_id = int(current["id"])
                if current_id in selected_ids:
                    continue
                selected_ids.add(current_id)
                stack.extend(children.get(current_id, []))
            matched_ids = set(selected_ids)
            allowed_topics = {int(topics_by_public[str(root["topic_public_id"])]["id"])}
        else:
            include_archived = bool(filters.get("include_archived", False))
            roles = set(filters.get("section_roles") or ())
            entry_types = set(filters.get("entry_types") or ())
            statuses = set(filters.get("statuses") or ())
            updated_since = filters.get("updated_since_revision")
            matched_ids = set()
            for row in entry_rows:
                if allowed_topics is not None and int(
                    topics_by_public[str(row["topic_public_id"])]["id"]
                ) not in allowed_topics:
                    continue
                if not include_archived and row["archived_at"] is not None:
                    continue
                if roles and row["section_role"] not in roles:
                    continue
                if entry_types and row["entry_type"] not in entry_types:
                    continue
                if statuses and row["status"] not in statuses:
                    continue
                if updated_since is not None and int(row["updated_revision"]) < int(
                    updated_since
                ):
                    continue
                matched_ids.add(int(row["id"]))
            selected_ids = set(matched_ids)
            if scope_type == "query":
                selected_ids |= self._ancestor_ids(
                    [entries_by_internal[item] for item in matched_ids],
                    entries_by_internal,
                )

        selected_topic_ids = {
            int(topics_by_public[str(entries_by_internal[item]["topic_public_id"])]["id"])
            for item in selected_ids
            if item in entries_by_internal
        }
        if allowed_topics is not None:
            selected_topic_ids |= allowed_topics
        include_archived = bool(filters.get("include_archived", False))
        if scope_type in {"space", "stage"} and allowed_topics is None:
            selected_topic_ids |= {
                int(row["id"])
                for row in topic_rows
                if include_archived or row["archived_at"] is None
            }
        selected_topics = [
            row
            for row in topic_rows
            if int(row["id"]) in selected_topic_ids
            and (include_archived or row["archived_at"] is None)
        ]
        selected_topic_internal = {int(row["id"]) for row in selected_topics}
        selected_sections = [
            row
            for row in section_rows
            if int(row["topic_id"]) in selected_topic_internal
        ]
        selected_sections.sort(
            key=lambda row: (
                str(row["topic_public_id"]),
                SECTION_ROLES.index(row["role"]),
            )
        )
        selected_entries = [
            row
            for row in entry_rows
            if int(row["id"]) in selected_ids
            and int(topics_by_public[str(row["topic_public_id"])]["id"])
            in selected_topic_internal
            and (include_archived or row["archived_at"] is None)
        ]
        public_by_internal = {
            int(row["id"]): str(row["public_id"]) for row in entry_rows
        }
        generated_codes = derive_generated_codes(entry_rows)
        selected_public = {public_by_internal[item] for item in selected_ids}
        relation_rows = conn.execute(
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
            WHERE f.public_id IN (SELECT value FROM json_each(?))
              AND t.public_id IN (SELECT value FROM json_each(?))
            ORDER BY f.public_id, r.relation_type, t.public_id
            """,
            (
                json.dumps(sorted(selected_public)),
                json.dumps(sorted(selected_public)),
            ),
        ).fetchall()
        topics = [topic_to_dict(row) for row in selected_topics]
        sections = [
            section_to_dict(
                row,
                focus=section_focus_to_dict(row, generated_codes),
            )
            for row in selected_sections
        ]
        entries = [
            entry_to_dict(
                row,
                context_only=scope_type == "query"
                and int(row["id"]) not in matched_ids,
                extensions=extensions_map.get(int(row["id"]), {}),
                plan_code=generated_codes["plan_code"].get(int(row["id"])),
                argument_code=generated_codes["argument_code"].get(int(row["id"])),
                test_code=generated_codes["test_code"].get(int(row["id"])),
            )
            for row in selected_entries
        ]
        relations = [relation_to_dict(row) for row in relation_rows]
        return topics, sections, entries, relations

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

    @staticmethod
    def _ancestor_ids(
        selected: list[sqlite3.Row], all_by_id: dict[int, sqlite3.Row]
    ) -> set[int]:
        result = {int(row["id"]) for row in selected}
        for row in selected:
            parent_id = row["parent_id"]
            seen: set[int] = set()
            while parent_id is not None and parent_id not in seen:
                seen.add(parent_id)
                result.add(parent_id)
                parent = all_by_id.get(parent_id)
                parent_id = parent["parent_id"] if parent is not None else None
        return result

    @staticmethod
    def _write_files(
        directory: Path,
        content: dict[str, Any],
        *,
        format: str,
        snapshot_id: str,
        generated_at: str,
        content_sha256: str,
    ) -> str:
        files: list[Path] = []
        if format == "json":
            payload = {
                "extraction_id": snapshot_id,
                "generated_at": generated_at,
                **content,
                "manifest": {"content_sha256": content_sha256},
            }
            target = directory / "snapshot.json"
            target.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            files.append(target)
        else:
            for name, rows in (
                ("topics.jsonl", content["topics"]),
                ("sections.jsonl", content["sections"]),
                ("entries.jsonl", content["entries"]),
                ("relations.jsonl", content["relations"]),
            ):
                target = directory / name
                target.write_text(
                    "".join(
                        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                        for row in rows
                    ),
                    encoding="utf-8",
                    newline="\n",
                )
                files.append(target)
        digest = hashlib.sha256()
        for path in files:
            digest.update(path.name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
        return digest.hexdigest()

    @staticmethod
    def _write_zip(directory: Path) -> None:
        target = directory / "snapshot.zip"
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(directory.iterdir()):
                if path != target and path.is_file():
                    archive.write(path, path.name)

    @staticmethod
    def _publish_directory(source: Path, target: Path) -> None:
        """Publish a completed snapshot directory despite transient Windows locks."""
        attempts = 8
        for attempt in range(attempts):
            try:
                os.replace(source, target)
                return
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(min(0.8, 0.05 * (1.6**attempt)))
