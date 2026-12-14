"""HTTP-facing JSON API for PlanList."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from .models import (
    PlanListError,
    validate_current_focus,
    validate_entry_delete,
    validate_entry_archive,
    validate_entry_unarchive,
    validate_entry_data_patch,
    validate_entry_patch,
    validate_entry_reorder,
    validate_extension_delete,
    validate_extension_patch,
    validate_extension_put,
    validate_focus,
    validate_public_batch_entries,
    validate_public_entry_create,
    validate_public_entry_move,
    validate_public_extract,
    validate_relation,
    validate_relation_remove,
    validate_resource_ref,
    validate_space_archive,
    validate_space_unarchive,
    validate_space_create,
    validate_space_fork,
    validate_stage_create,
    validate_stage_seal,
    validate_topic_archive,
    validate_topic_unarchive,
    validate_topic_create,
    validate_topic_patch,
    validate_workspace_backup,
    validate_workspace_restore,
)
from .queries import Queries
from .service import PlanListService

RouteHandler = Callable[
    [re.Match[str], dict[str, str], dict[str, Any]],
    "ApiResponse",
]

QUERY_FIELDS_BY_HANDLER = {
    "_resolve_ref": frozenset({"ref"}),
    "_index": frozenset({"space_ref", "stage_ref", "limit"}),
    "_list_spaces": frozenset({"include_archived"}),
    "_list_topics": frozenset({"include_archived"}),
    "_search": frozenset({"q", "limit", "include_archived"}),
    "_topic_tree": frozenset({"depth", "include_archived"}),
}


@dataclass
class ApiResponse:
    status: int
    payload: dict[str, Any] | None = None
    file: Path | None = None
    content_type: str = "application/json; charset=utf-8"
    download_name: str = ""


class PlanListAPI:
    """Stable Agent-facing API over the internal transactional service."""

    def __init__(self, service: PlanListService) -> None:
        self.service = service
        self.queries = Queries(service.database)

    def dispatch(
        self,
        method: str,
        raw_path: str,
        body: dict[str, Any] | None,
    ) -> ApiResponse:
        parsed = urlparse(raw_path)
        if not parsed.path.startswith("/api/v1/"):
            raise PlanListError("api.not_found", "未知 API 路径", status=404)
        path = parsed.path.removeprefix("/api/v1/").strip("/")
        parsed_query = parse_qs(parsed.query, keep_blank_values=True)
        repeated = sorted(
            key for key, values in parsed_query.items() if len(values) != 1
        )
        if repeated:
            raise PlanListError(
                "request.query_invalid",
                f"查询参数不能重复: {', '.join(repeated)}",
            )
        query = {key: values[0] for key, values in parsed_query.items()}
        body = body or {}
        path_matched = False
        for route_method, pattern, handler in self._routes():
            match = re.fullmatch(pattern, path)
            if match is None:
                continue
            path_matched = True
            if route_method == method:
                self._validate_query_fields(
                    query,
                    QUERY_FIELDS_BY_HANDLER.get(handler.__name__, frozenset()),
                )
                return handler(match, query, body)
        if path_matched:
            raise PlanListError(
                "api.method_not_allowed",
                f"{method} 不适用于该资源",
                status=405,
            )
        raise PlanListError("api.not_found", "未知 API 路径", status=404)

    def _routes(self) -> list[tuple[str, str, RouteHandler]]:
        return [
            ("GET", r"health", self._health),
            ("GET", r"workspace", self._workspace),
            ("GET", r"workspace/check", self._check_workspace),
            ("GET", r"workspace/focus", self._get_focus),
            ("PUT", r"workspace/focus", self._set_focus),
            ("GET", r"workspace/backups", self._list_workspace_backups),
            ("POST", r"workspace/backups", self._create_workspace_backup),
            ("POST", r"workspace/restore", self._restore_workspace),
            ("GET", r"refs/resolve", self._resolve_ref),
            ("GET", r"index", self._index),
            ("GET", r"spaces", self._list_spaces),
            ("POST", r"spaces", self._create_space),
            ("GET", r"spaces/(?P<space_id>[^/]+)", self._get_space),
            ("GET", r"spaces/(?P<space_id>[^/]+)/revision", self._revision),
            ("POST", r"spaces/(?P<space_id>[^/]+)/fork", self._fork_space),
            ("POST", r"spaces/(?P<space_id>[^/]+)/archive", self._archive_space),
            (
                "POST",
                r"spaces/(?P<space_id>[^/]+)/unarchive",
                self._unarchive_space,
            ),
            ("GET", r"spaces/(?P<space_id>[^/]+)/topics", self._list_topics),
            ("POST", r"spaces/(?P<space_id>[^/]+)/topics", self._create_topic),
            ("GET", r"spaces/(?P<space_id>[^/]+)/search", self._search),
            ("GET", r"spaces/(?P<space_id>[^/]+)/stages", self._list_stages),
            ("POST", r"spaces/(?P<space_id>[^/]+)/stages", self._create_stage),
            ("GET", r"stages/(?P<stage_id>[^/]+)", self._get_stage),
            ("POST", r"stages/(?P<stage_id>[^/]+)/seal", self._seal_stage),
            ("GET", r"topics/(?P<topic_id>[^/]+)", self._get_topic),
            ("PATCH", r"topics/(?P<topic_id>[^/]+)", self._update_topic),
            ("GET", r"topics/(?P<topic_id>[^/]+)/tree", self._topic_tree),
            (
                "GET",
                r"topics/(?P<topic_id>[^/]+)/current-state",
                self._current_state,
            ),
            (
                "PUT",
                r"topics/(?P<topic_id>[^/]+)/current-state/focus",
                self._set_current_focus,
            ),
            ("POST", r"topics/(?P<topic_id>[^/]+)/archive", self._archive_topic),
            (
                "POST",
                r"topics/(?P<topic_id>[^/]+)/unarchive",
                self._unarchive_topic,
            ),
            ("POST", r"topics/(?P<topic_id>[^/]+)/entries", self._create_entry),
            (
                "POST",
                r"topics/(?P<topic_id>[^/]+)/entries/batch",
                self._create_entries,
            ),
            ("GET", r"entries/(?P<entry_id>[^/]+)", self._get_entry),
            ("PATCH", r"entries/(?P<entry_id>[^/]+)", self._update_entry),
            ("PATCH", r"entries/(?P<entry_id>[^/]+)/data", self._update_entry_data),
            (
                "PUT",
                r"entries/(?P<entry_id>[^/]+)/extensions/(?P<namespace>[^/]+)",
                self._put_extension,
            ),
            (
                "PATCH",
                r"entries/(?P<entry_id>[^/]+)/extensions/(?P<namespace>[^/]+)",
                self._patch_extension,
            ),
            (
                "DELETE",
                r"entries/(?P<entry_id>[^/]+)/extensions/(?P<namespace>[^/]+)",
                self._delete_extension,
            ),
            ("POST", r"entries/(?P<entry_id>[^/]+)/move", self._move_entry),
            ("POST", r"entries/(?P<entry_id>[^/]+)/reorder", self._reorder_entry),
            ("POST", r"entries/(?P<entry_id>[^/]+)/archive", self._archive_entry),
            (
                "POST",
                r"entries/(?P<entry_id>[^/]+)/unarchive",
                self._unarchive_entry,
            ),
            ("DELETE", r"entries/(?P<entry_id>[^/]+)", self._delete_entry),
            ("GET", r"entries/(?P<entry_id>[^/]+)/history", self._history),
            ("POST", r"entries/(?P<entry_id>[^/]+)/relations", self._add_relation),
            (
                "DELETE",
                r"entries/(?P<entry_id>[^/]+)/relations/(?P<relation_id>[^/]+)",
                self._remove_relation,
            ),
            ("POST", r"spaces/(?P<space_id>[^/]+)/extract", self._extract),
            (
                "GET",
                r"spaces/(?P<space_id>[^/]+)/extractions",
                self._list_extractions,
            ),
            ("GET", r"extractions/(?P<extraction_id>[^/]+)", self._get_extraction),
            (
                "GET",
                r"extractions/(?P<extraction_id>[^/]+)/manifest",
                self._extraction_manifest,
            ),
            (
                "GET",
                r"extractions/(?P<extraction_id>[^/]+)/download",
                self._extraction_download,
            ),
        ]

    def _health(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read({"integrity": self.service.database.integrity_check()})

    def _workspace(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(self.queries.workspace())

    def _check_workspace(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {
                "integrity": self.service.database.integrity_check(),
                "structure": self.queries.structure_report(),
            }
        )

    def _get_focus(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read({"focus": self.service.database.state_get("focus")})

    def _set_focus(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(self.service.set_focus(validate_focus(body)))

    def _list_workspace_backups(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {"backups": self.service.database.list_backups()}
        )

    def _create_workspace_backup(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        validate_workspace_backup(body)
        target = self.service.database.backup()
        return self._read(
            {
                "backup": {
                    "name": target.name,
                    "path": str(target.resolve()),
                    "size_bytes": target.stat().st_size,
                }
            }
        )

    def _restore_workspace(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        data = validate_workspace_restore(body)
        restored = self.service.database.restore(
            Path(data["source"]),
            confirmed_by_user=True,
        )
        return self._read(
            {
                **restored,
                "integrity": self.service.database.integrity_check(),
            }
        )

    def _resolve_ref(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        ref = validate_resource_ref(query.get("ref"))
        return self._read({"resource": self.queries.resolve_ref(ref)})

    def _index(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_ref = validate_resource_ref(query.get("space_ref"))
        stage_ref = (
            validate_resource_ref(query.get("stage_ref"))
            if query.get("stage_ref")
            else None
        )
        return self._read(
            self.queries.light_index(
                space_ref,
                stage_ref_value=stage_ref,
                limit=self._query_int(
                    query,
                    "limit",
                    default=200,
                    minimum=1,
                    maximum=500,
                ),
            )
        )

    def _list_spaces(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {
                "spaces": self.queries.list_spaces(
                    include_archived=self._query_bool(query, "include_archived")
                )
            }
        )

    def _create_space(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(self.service.create_space(validate_space_create(body)))

    def _get_space(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read({"space": self.queries.get_space(match["space_id"])})

    def _revision(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(self.queries.revision(match["space_id"]))

    def _fork_space(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.fork_space(match["space_id"], validate_space_fork(body))
        )

    def _archive_space(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.archive_space(
                match["space_id"], validate_space_archive(body)
            )
        )

    def _unarchive_space(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.unarchive_space(
                match["space_id"], validate_space_unarchive(body)
            )
        )

    def _list_topics(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {
                "topics": self.queries.list_topics(
                    match["space_id"],
                    include_archived=self._query_bool(query, "include_archived"),
                )
            }
        )

    def _create_topic(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.create_topic(
                match["space_id"], validate_topic_create(body)
            )
        )

    def _search(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        if "q" not in query:
            raise PlanListError(
                "request.query_invalid",
                "search 必须提供 q 查询参数",
            )
        return self._read(
            self.queries.search(
                match["space_id"],
                query.get("q", ""),
                limit=self._query_int(
                    query,
                    "limit",
                    default=100,
                    minimum=1,
                    maximum=500,
                ),
                include_archived=self._query_bool(query, "include_archived"),
            )
        )

    def _list_stages(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {"stages": self.queries.list_stages(match["space_id"])}
        )

    def _create_stage(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.create_stage(
                match["space_id"], validate_stage_create(body)
            )
        )

    def _get_stage(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read({"stage": self.queries.get_stage(match["stage_id"])})

    def _seal_stage(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("stage", match["stage_id"])
        return self._write(
            self.service.seal_stage(
                space_id, match["stage_id"], validate_stage_seal(body)
            )
        )

    def _get_topic(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read({"topic": self.queries.get_topic(match["topic_id"])})

    def _update_topic(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.update_topic(
                space_id, match["topic_id"], validate_topic_patch(body)
            )
        )

    def _topic_tree(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._read(
            self.queries.topic_tree(
                space_id,
                match["topic_id"],
                depth=self._query_int(
                    query,
                    "depth",
                    default=100,
                    minimum=1,
                    maximum=100,
                ),
                include_archived=self._query_bool(query, "include_archived"),
            )
        )

    def _current_state(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._read(
            self.queries.current_state(space_id, match["topic_id"])
        )

    def _set_current_focus(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.set_current_focus(
                space_id,
                match["topic_id"],
                validate_current_focus(body),
            )
        )

    def _archive_topic(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.archive_topic(
                space_id, match["topic_id"], validate_topic_archive(body)
            )
        )

    def _unarchive_topic(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.unarchive_topic(
                space_id, match["topic_id"], validate_topic_unarchive(body)
            )
        )

    def _create_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.create_entry(
                space_id,
                match["topic_id"],
                validate_public_entry_create(body),
            )
        )

    def _create_entries(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("topic", match["topic_id"])
        return self._write(
            self.service.create_entries(
                space_id,
                match["topic_id"],
                validate_public_batch_entries(body),
            )
        )

    def _get_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._read(
            {"entry": self.queries.get_entry(space_id, match["entry_id"])}
        )

    def _update_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.update_entry(
                space_id, match["entry_id"], validate_entry_patch(body)
            )
        )

    def _update_entry_data(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.update_entry_data(
                space_id,
                match["entry_id"],
                validate_entry_data_patch(body),
            )
        )

    def _put_extension(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.put_extension(
                space_id,
                match["entry_id"],
                match["namespace"],
                validate_extension_put(body),
            )
        )

    def _patch_extension(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.patch_extension(
                space_id,
                match["entry_id"],
                match["namespace"],
                validate_extension_patch(body),
            )
        )

    def _delete_extension(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.delete_extension(
                space_id,
                match["entry_id"],
                match["namespace"],
                validate_extension_delete(body),
            )
        )

    def _move_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.move_entry(
                space_id,
                match["entry_id"],
                validate_public_entry_move(body),
            )
        )

    def _reorder_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.reorder_entry(
                space_id, match["entry_id"], validate_entry_reorder(body)
            )
        )

    def _archive_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.archive_entry(
                space_id, match["entry_id"], validate_entry_archive(body)
            )
        )

    def _unarchive_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.unarchive_entry(
                space_id,
                match["entry_id"],
                validate_entry_unarchive(body),
            )
        )

    def _delete_entry(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.delete_entry(
                space_id,
                match["entry_id"],
                validate_entry_delete(body),
            )
        )

    def _history(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._read(
            {"history": self.queries.history(space_id, match["entry_id"])}
        )

    def _add_relation(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.add_relation(
                space_id, match["entry_id"], validate_relation(body)
            )
        )

    def _remove_relation(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        space_id = self.queries.owner_space_id("entry", match["entry_id"])
        return self._write(
            self.service.remove_relation(
                space_id,
                match["entry_id"],
                match["relation_id"],
                validate_relation_remove(body),
            )
        )

    def _extract(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._write(
            self.service.extract(
                match["space_id"], validate_public_extract(body)
            )
        )

    def _list_extractions(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {"extractions": self.queries.list_snapshots(match["space_id"])}
        )

    def _get_extraction(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return self._read(
            {"extraction": self.queries.get_snapshot(match["extraction_id"])}
        )

    def _extraction_manifest(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        return ApiResponse(
            status=200,
            file=self.queries.snapshot_file(match["extraction_id"], manifest=True),
            content_type="application/json; charset=utf-8",
            download_name="manifest.json",
        )

    def _extraction_download(
        self, match: re.Match[str], query: dict[str, str], body: dict[str, Any]
    ) -> ApiResponse:
        extraction_id = match["extraction_id"]
        return ApiResponse(
            status=200,
            file=self.queries.snapshot_file(extraction_id),
            content_type="application/zip",
            download_name=f"{extraction_id}.zip",
        )

    @staticmethod
    def _read(data: dict[str, Any]) -> ApiResponse:
        return ApiResponse(status=200, payload={"ok": True, "data": data})

    @staticmethod
    def _write(result: dict[str, Any]) -> ApiResponse:
        payload = {
            "ok": True,
            "revision": result["revision"],
            "data": result["data"],
        }
        if result.get("replayed"):
            payload["replayed"] = True
        return ApiResponse(status=200, payload=payload)

    @staticmethod
    @staticmethod
    def _validate_query_fields(
        query: dict[str, str],
        allowed: set[str] | frozenset[str],
    ) -> None:
        unknown = sorted(set(query) - allowed)
        if unknown:
            raise PlanListError(
                "request.unknown_query",
                f"不支持查询参数: {', '.join(unknown)}",
            )

    @staticmethod
    def _query_int(
        query: dict[str, str],
        key: str,
        *,
        default: int,
        minimum: int,
        maximum: int | None = None,
    ) -> int:
        raw = query.get(key)
        if raw is None:
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError) as error:
            raise PlanListError(
                "request.query_invalid",
                f"{key} 必须是整数",
            ) from error
        if value < minimum or (maximum is not None and value > maximum):
            bounds = (
                f"{minimum}..{maximum}"
                if maximum is not None
                else f">={minimum}"
            )
            raise PlanListError(
                "request.query_invalid",
                f"{key} 必须在 {bounds} 范围内",
            )
        return value

    @staticmethod
    def _query_bool(query: dict[str, str], key: str) -> bool:
        raw = query.get(key)
        if raw is None:
            return False
        normalized = raw.strip().lower()
        if normalized in {"true", "1"}:
            return True
        if normalized in {"false", "0"}:
            return False
        raise PlanListError(
            "request.query_invalid",
            f"{key} 必须是 true/false 或 1/0",
        )
