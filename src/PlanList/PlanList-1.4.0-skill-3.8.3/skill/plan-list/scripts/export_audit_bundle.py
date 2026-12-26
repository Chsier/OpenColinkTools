#!/usr/bin/env python3
"""Export a verifiable PlanList stage closure or preview audit bundle."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


DEFAULT_API = "http://127.0.0.1:8766/api/v1"
AUDIT_SCHEMA_VERSION = 2
CHECKLIST_SCHEMA_VERSION = 1
GENERATOR_VERSION = "1.3.0"
SKILL_VERSION = "3.8.3"
REVIEW_STATUS_VALUES = {"pending", "in_progress", "done", "blocked"}
REVIEW_DECISION_VALUES = {
    "pending",
    "no_change",
    "update",
    "defer",
    "conflict",
}
REVIEW_VERDICT_VALUES = {
    "implemented",
    "partial",
    "missing",
    "conflict",
    "not_applicable",
}
REVIEW_WRITE_STATUS_VALUES = {"written", "verified", "failed"}
SPACE_REF_RE = re.compile(r"^SPC:[a-z][a-z0-9-]{1,31}$")
STAGE_REF_RE = re.compile(
    r"^STG:[a-z][a-z0-9-]{1,31}\.[a-z][a-z0-9-]{1,31}$"
)
TOPIC_REF_RE = re.compile(
    r"^TOP:[a-z][a-z0-9-]{1,31}\.[a-z][a-z0-9-]{1,31}$"
)
JSONL_FILES = (
    "topics.jsonl",
    "sections.jsonl",
    "entries.jsonl",
    "relations.jsonl",
)
AUDIT_BUNDLE_FILES = (
    "manifest.json",
    "resource-index.jsonl",
    "audit-items.jsonl",
    "review-sheet.jsonl",
    "source-extraction.zip",
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class AuditExportError(Exception):
    """Stable script error with a machine-readable payload."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        exit_code: int = 1,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.details = details or {}

    def payload(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            },
        }


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_object(value: Any) -> str:
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.write_text(
        "".join(canonical_json(row) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def normalize_path(value: str | Path) -> Path:
    return Path(value).expanduser().resolve()


def same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve())) == os.path.normcase(
        str(right.resolve())
    )


class ApiClient:
    def __init__(self, api_url: str) -> None:
        self.api_url = api_url.rstrip("/")

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
    ) -> bytes:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.api_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raw = error.read()
            code = f"api.http_{error.code}"
            message = f"PlanList API 返回 HTTP {error.code}"
            details: dict[str, Any] = {}
            try:
                payload = json.loads(raw.decode("utf-8"))
                api_error = payload.get("error", {})
                if isinstance(api_error, dict):
                    code = str(api_error.get("code") or code)
                    message = str(api_error.get("message") or message)
                    raw_details = api_error.get("details")
                    if isinstance(raw_details, dict):
                        details = raw_details
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            raise AuditExportError(code, message, details=details) from error
        except (OSError, urllib.error.URLError) as error:
            raise AuditExportError(
                "api.unreachable",
                f"无法连接 PlanList API: {self.api_url}",
                details={"cause": str(error)},
            ) from error

    def get_envelope(self, path: str) -> dict[str, Any]:
        raw = self._request("GET", path)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AuditExportError(
                "api.invalid_json",
                f"PlanList API 返回了非法 JSON: {path}",
            ) from error
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise AuditExportError(
                "api.invalid_envelope",
                f"PlanList API 读取响应无效: {path}",
            )
        return payload

    def get_data(self, path: str) -> dict[str, Any]:
        payload = self.get_envelope(path)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise AuditExportError(
                "api.invalid_data",
                f"PlanList API 未返回 data object: {path}",
            )
        return data

    def post_envelope(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        raw = self._request("POST", path, body=body)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AuditExportError(
                "api.invalid_json",
                f"PlanList API 返回了非法 JSON: {path}",
            ) from error
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise AuditExportError(
                "api.invalid_envelope",
                f"PlanList API 写入响应无效: {path}",
            )
        return payload

    def download(self, path: str) -> bytes:
        return self._request("GET", path)


def resolve_resource(api: ApiClient, ref: str, expected_type: str) -> dict[str, Any]:
    query = urllib.parse.quote(ref, safe="")
    payload = api.get_data(f"/refs/resolve?ref={query}")
    resource = payload.get("resource")
    if not isinstance(resource, dict) or resource.get("type") != expected_type:
        raise AuditExportError(
            f"{expected_type}.not_found",
            f"ref 无法解析为 {expected_type}: {ref}",
        )
    return resource


def resolve_topic_context(
    api: ApiClient,
    topic_ref: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not TOPIC_REF_RE.fullmatch(topic_ref):
        raise AuditExportError(
            "topic_ref_invalid",
            "topic-ref 必须是合法的 TOP:<space>.<topic>",
            exit_code=2,
        )
    topic = resolve_resource(api, topic_ref, "topic")
    parent_ref = topic.get("parent_ref")
    if not isinstance(parent_ref, str) or not SPACE_REF_RE.fullmatch(parent_ref):
        raise AuditExportError(
            "topic.space_missing",
            "Topic 缺少合法的所属 Space ref",
            details={"topic_ref": topic_ref, "parent_ref": parent_ref},
        )
    space = resolve_resource(api, parent_ref, "space")
    return topic, space


def resolve_stage_context(
    api: ApiClient,
    stage_ref: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not STAGE_REF_RE.fullmatch(stage_ref):
        raise AuditExportError(
            "stage_ref_invalid",
            "stage-ref 必须是合法的 STG:<space>.<stage>",
            exit_code=2,
        )
    stage = resolve_resource(api, stage_ref, "stage")
    parent_ref = stage.get("parent_ref")
    if not isinstance(parent_ref, str) or not SPACE_REF_RE.fullmatch(parent_ref):
        raise AuditExportError(
            "stage.space_missing",
            "Stage 缺少合法的所属 Space ref",
            details={"stage_ref": stage_ref, "parent_ref": parent_ref},
        )
    space = resolve_resource(api, parent_ref, "space")
    return stage, space


def discover_unique_active_stage(api: ApiClient) -> dict[str, Any]:
    spaces = api.get_data("/spaces?include_archived=false").get("spaces", [])
    candidates: list[dict[str, Any]] = []
    if isinstance(spaces, list):
        for space in spaces:
            if not isinstance(space, dict) or not space.get("id"):
                continue
            stages = api.get_data(f"/spaces/{space['id']}/stages").get(
                "stages", []
            )
            if not isinstance(stages, list):
                continue
            for stage in stages:
                if (
                    isinstance(stage, dict)
                    and stage.get("status") == "active"
                    and stage.get("ref")
                ):
                    candidates.append(
                        {
                            "ref": stage["ref"],
                            "name": stage.get("name"),
                            "sequence": stage.get("sequence"),
                            "space_ref": stage.get("space_ref")
                            or space.get("ref"),
                        }
                    )
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise AuditExportError(
            "stage.not_found",
            "当前 workspace 没有可封口的活动 Stage",
        )
    raise AuditExportError(
        "stage.selection_required",
        "当前 workspace 有多个活动 Stage；请显式提供 --stage-ref",
        exit_code=2,
        details={"candidates": candidates},
    )


def discover_unique_topic(api: ApiClient) -> dict[str, Any]:
    spaces = api.get_data("/spaces?include_archived=false").get("spaces", [])
    candidates: list[dict[str, Any]] = []
    if isinstance(spaces, list):
        for space in spaces:
            if not isinstance(space, dict) or not space.get("id"):
                continue
            topics = api.get_data(
                f"/spaces/{space['id']}/topics?include_archived=false"
            ).get("topics", [])
            if not isinstance(topics, list):
                continue
            for topic in topics:
                if isinstance(topic, dict) and topic.get("ref"):
                    candidates.append(
                        {
                            "ref": topic["ref"],
                            "title": topic.get("title"),
                            "space_ref": topic.get("space_ref")
                            or space.get("ref"),
                        }
                    )
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise AuditExportError(
            "topic.not_found",
            "当前 workspace 没有可导出的活动 Topic",
        )
    raise AuditExportError(
        "topic.selection_required",
        "当前 workspace 有多个活动 Topic；请显式提供 --topic-ref",
        exit_code=2,
        details={"candidates": candidates},
    )


def resolve_export_selection(
    api: ApiClient,
    args: argparse.Namespace,
) -> dict[str, Any]:
    stage_ref = args.stage_ref
    topic_ref = args.topic_ref
    space_ref = args.space_ref
    selected = sum(bool(value) for value in (stage_ref, topic_ref, space_ref))
    if selected > 1:
        raise AuditExportError(
            "selection.conflict",
            "--stage-ref、--topic-ref、--space-ref 只能三选一",
            exit_code=2,
        )
    if space_ref:
        if not SPACE_REF_RE.fullmatch(space_ref):
            raise AuditExportError(
                "space_ref_invalid",
                "space-ref 必须是合法的 SPC:key",
                exit_code=2,
            )
        space = resolve_resource(api, space_ref, "space")
        return {"scope": "space", "space": space, "final": False}
    if topic_ref:
        topic, space = resolve_topic_context(api, str(topic_ref))
        return {"scope": "topic", "space": space, "topic": topic, "final": False}
    if not stage_ref:
        stage_ref = discover_unique_active_stage(api)["ref"]
    stage, space = resolve_stage_context(api, str(stage_ref))
    return {"scope": "stage", "space": space, "stage": stage, "final": True}


def bundle_identity(
    *,
    scope: str,
    space: dict[str, Any],
    topic: dict[str, Any] | None,
    stage: dict[str, Any] | None,
    revision: int,
    extraction_id: str,
) -> tuple[str, str, str]:
    space_key = str(space["ref"]).removeprefix("SPC:")
    if scope == "topic" and topic is not None:
        topic_key = str(topic["key"])
        selector = f"{space_key}-{topic_key}"
        bundle_id = f"PLA:{space_key}.{topic_key}:r{revision}:{extraction_id}"
    elif scope == "stage" and stage is not None:
        stage_key = str(stage["key"])
        selector = f"{space_key}-{stage_key}"
        bundle_id = f"PSC:{space_key}.{stage_key}:r{revision}:{extraction_id}"
    else:
        selector = space_key
        bundle_id = f"PLA:{space_key}:r{revision}:{extraction_id}"
    directory = (
        (
            f"planlist-stage-audit-{selector}-r{revision}-{extraction_id}"
            if scope == "stage"
            else f"planlist-audit-{selector}-r{revision}-{extraction_id}"
        )
    )
    return bundle_id, directory, space_key


def validate_extraction_manifest(
    manifest: dict[str, Any],
    *,
    workspace: dict[str, Any],
    revision: int,
    extraction_id: str,
    expected_scope: str = "space",
    expected_topic_id: str | None = None,
    expected_stage_ref: str | None = None,
) -> dict[str, Any]:
    if manifest.get("extraction_id") != extraction_id:
        raise AuditExportError(
            "extraction.manifest_id_mismatch",
            "提取 manifest 与请求的 extraction_id 不一致",
        )
    if manifest.get("revision") != revision:
        raise AuditExportError(
            "extraction.revision_mismatch",
            "提取 manifest revision 与锁定 revision 不一致",
        )
    if manifest.get("workspace_id") != workspace.get("id"):
        raise AuditExportError(
            "extraction.workspace_mismatch",
            "提取 manifest 的 workspace_id 不一致",
        )
    expected_extraction_scope = {
        "topic": "subtree",
        "stage": "stage",
        "space": "space",
    }.get(expected_scope)
    if expected_extraction_scope is None:
        raise AuditExportError(
            "extraction.scope_mismatch",
            "不支持的审计导出 scope",
            details={"scope": expected_scope},
        )
    if manifest.get("scope") != expected_extraction_scope:
        raise AuditExportError(
            "extraction.scope_mismatch",
            "提取 scope 与审计选择不一致",
            details={
                "expected": expected_extraction_scope,
                "actual": manifest.get("scope"),
            },
        )
    if manifest.get("filters", {}).get("include_archived") is not True:
        raise AuditExportError(
            "extraction.archived_not_included",
            "审计导出必须包含 archived 资源",
        )
    if expected_scope == "topic":
        if manifest.get("filters", {}).get("topic_id") != expected_topic_id:
            raise AuditExportError(
                "extraction.topic_mismatch",
                "提取 filters.topic_id 与所选 Topic 不一致",
            )
        if len(manifest.get("topics", [])) != 1:
            raise AuditExportError(
                "extraction.topic_count_invalid",
                "Topic 审计导出必须恰好包含一个 Topic",
            )
    elif expected_scope == "stage":
        stage = manifest.get("stage")
        if not isinstance(stage, dict) or stage.get("ref") != expected_stage_ref:
            raise AuditExportError(
                "extraction.stage_mismatch",
                "Stage 审计提取未精确命中所选 Stage",
                details={
                    "expected": expected_stage_ref,
                    "actual": stage.get("ref") if isinstance(stage, dict) else None,
                },
            )
        if stage.get("status") != "sealed":
            raise AuditExportError(
                "extraction.stage_not_sealed",
                "Stage 审计提取对应的 Stage 未封存",
            )
        if stage.get("sealed_revision") != revision:
            raise AuditExportError(
                "extraction.stage_revision_mismatch",
                "Stage sealed_revision 与审计快照 revision 不一致",
            )
        unsealed_topics = [
            topic.get("ref")
            for topic in manifest.get("topics", [])
            if not isinstance(topic, dict) or topic.get("archived_at") is None
        ]
        if unsealed_topics:
            raise AuditExportError(
                "extraction.topics_not_sealed",
                "Stage 审计快照中存在未封存 Topic",
                details={"refs": unsealed_topics},
            )

    stable_manifest = dict(manifest)
    stable_manifest.pop("extraction_id", None)
    stable_manifest.pop("generated_at", None)
    stable_manifest.pop("manifest", None)
    manifest_meta = manifest.get("manifest")
    if not isinstance(manifest_meta, dict):
        raise AuditExportError(
            "extraction.manifest_invalid",
            "提取 manifest 缺少 manifest 校验块",
        )
    expected_content_hash = sha256_object(stable_manifest)
    if manifest_meta.get("content_sha256") != expected_content_hash:
        raise AuditExportError(
            "extraction.content_hash_mismatch",
            "提取 manifest content_sha256 校验失败",
        )

    expected_counts = {
        "topic_count": len(manifest.get("topics", [])),
        "entry_count": len(manifest.get("entries", [])),
        "relation_count": len(manifest.get("relations", [])),
    }
    for key, count in expected_counts.items():
        if manifest_meta.get(key) != count:
            raise AuditExportError(
                "extraction.count_mismatch",
                f"提取 manifest {key} 计数不一致",
                details={"key": key, "expected": count},
            )
    expected_section_count = len(manifest.get("topics", [])) * 3
    if len(manifest.get("sections", [])) != expected_section_count:
        raise AuditExportError(
            "extraction.section_count_mismatch",
            "提取 manifest sections 数量不等于 topics × 3",
            details={"expected": expected_section_count},
        )
    return manifest_meta


def verify_extraction_zip(
    zip_bytes: bytes,
    *,
    api_manifest: dict[str, Any],
) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            members = set(archive.namelist())
            expected_members = set(JSONL_FILES) | {"manifest.json"}
            if members != expected_members:
                raise AuditExportError(
                    "extraction.zip_members_invalid",
                    "提取 ZIP 成员不符合标准",
                    details={
                        "missing": sorted(expected_members - members),
                        "extra": sorted(members - expected_members),
                    },
                )
            embedded_manifest = json.loads(
                archive.read("manifest.json").decode("utf-8")
            )
            if canonical_json(embedded_manifest) != canonical_json(api_manifest):
                raise AuditExportError(
                    "extraction.zip_manifest_mismatch",
                    "ZIP 内 manifest 与下载 manifest 不一致",
                )
            digest = hashlib.sha256()
            file_sizes: dict[str, int] = {}
            for name in JSONL_FILES:
                content = archive.read(name)
                file_sizes[name] = len(content)
                digest.update(name.encode("utf-8"))
                digest.update(b"\0")
                digest.update(content)
    except zipfile.BadZipFile as error:
        raise AuditExportError(
            "extraction.zip_invalid",
            "提取 ZIP 无法读取",
        ) from error

    expected_file_hash = api_manifest.get("manifest", {}).get("file_sha256")
    if digest.hexdigest() != expected_file_hash:
        raise AuditExportError(
            "extraction.file_hash_mismatch",
            "提取 ZIP 内 JSONL file_sha256 校验失败",
        )
    return {
        "sha256": sha256_bytes(zip_bytes),
        "bytes": len(zip_bytes),
        "file_sizes": file_sizes,
        "file_sha256": digest.hexdigest(),
    }


def resource_row(
    *,
    kind: str,
    resource_id: str,
    source: dict[str, Any],
    ref: str | None = None,
    parent_ref: str | None = None,
    status: str | None = None,
    archived: bool = False,
) -> dict[str, Any]:
    return {
        "resource_kind": kind,
        "resource_id": resource_id,
        "ref": ref,
        "parent_ref": parent_ref,
        "status": status,
        "archived": archived,
        "source_sha256": sha256_object(source),
        "source": source,
    }


def build_resource_index(
    *,
    workspace: dict[str, Any],
    space: dict[str, Any],
    stages: list[dict[str, Any]],
    topics: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    relations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    topic_ref_by_id = {topic["id"]: topic["ref"] for topic in topics}
    rows = [
        resource_row(
            kind="workspace",
            resource_id=f"workspace:{workspace['id']}",
            source=workspace,
            status="active",
        ),
        resource_row(
            kind="space",
            resource_id=space["ref"],
            ref=space["ref"],
            source=space,
            status=space.get("status"),
            archived=space.get("archived_at") is not None,
        ),
    ]
    for stage in stages:
        rows.append(
            resource_row(
                kind="stage",
                resource_id=stage["ref"],
                ref=stage["ref"],
                parent_ref=stage.get("space_ref"),
                source=stage,
                status=stage.get("status"),
            )
        )
    for topic in topics:
        rows.append(
            resource_row(
                kind="topic",
                resource_id=topic["ref"],
                ref=topic["ref"],
                parent_ref=topic.get("space_ref"),
                source=topic,
                status=topic.get("status"),
                archived=topic.get("archived_at") is not None,
            )
        )
    for section in sections:
        rows.append(
            resource_row(
                kind="section",
                resource_id=f"section:{section['id']}",
                parent_ref=topic_ref_by_id.get(section["topic_id"]),
                source=section,
                status="active",
            )
        )
    for entry in entries:
        rows.append(
            resource_row(
                kind="entry",
                resource_id=entry["ref"],
                ref=entry["ref"],
                parent_ref=entry.get("parent_ref") or entry.get("topic_ref"),
                source=entry,
                status=entry.get("status"),
                archived=entry.get("archived_at") is not None,
            )
        )
    for relation in relations:
        rows.append(
            resource_row(
                kind="relation",
                resource_id=f"relation:{relation['id']}",
                ref=relation["id"],
                parent_ref=relation.get("from_ref"),
                source=relation,
                status=relation.get("relation_type"),
            )
        )
    return rows


def build_audit_items(
    *,
    topics: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    relations: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    entries_by_id = {entry["id"]: entry for entry in entries}
    topics_by_ref = {topic["ref"]: topic for topic in topics}
    topic_ref_by_id = {topic["id"]: topic["ref"] for topic in topics}
    sections_by_topic_and_code = {
        (section["topic_id"], section["section"]): section
        for section in sections
    }
    focus_by_topic: dict[str, dict[str, Any]] = {}
    for section in sections:
        if section["section"] == "C" and section.get("focus"):
            topic_ref = topic_ref_by_id.get(section["topic_id"])
            if topic_ref is not None:
                focus_by_topic[topic_ref] = section["focus"]

    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry.get("parent_id"):
            children_by_parent.setdefault(entry["parent_id"], []).append(entry)
    relations_from: dict[str, list[dict[str, Any]]] = {}
    relations_to: dict[str, list[dict[str, Any]]] = {}
    for relation in relations:
        relations_from.setdefault(relation["from_entry_id"], []).append(relation)
        relations_to.setdefault(relation["to_entry_id"], []).append(relation)

    ancestors_cache: dict[str, list[str]] = {}

    def ancestors(entry: dict[str, Any]) -> list[str]:
        entry_id = entry["id"]
        if entry_id in ancestors_cache:
            return ancestors_cache[entry_id]
        result: list[str] = []
        seen = {entry_id}
        parent_id = entry.get("parent_id")
        while parent_id:
            if parent_id in seen:
                raise AuditExportError(
                    "audit.entry_parent_cycle",
                    f"Entry 父子关系出现循环: {entry_id}",
                )
            seen.add(parent_id)
            parent = entries_by_id.get(parent_id)
            if parent is None:
                raise AuditExportError(
                    "audit.entry_parent_missing",
                    f"Entry 缺少父项: {entry_id}",
                    details={"missing_parent_id": parent_id},
                )
            result.append(parent["ref"])
            parent_id = parent.get("parent_id")
        result.reverse()
        ancestors_cache[entry_id] = result
        return result

    entries_by_topic: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        entries_by_topic.setdefault(entry["topic_ref"], []).append(entry)

    audit_items: list[dict[str, Any]] = []
    for topic in topics:
        topic_entries = entries_by_topic.get(topic["ref"], [])
        audit_items.append(
            {
                "audit_id": f"topic:{topic['ref']}",
                "item_kind": "topic",
                "space_ref": topic["space_ref"],
                "topic_ref": topic["ref"],
                "topic_id": topic["id"],
                "title": topic["title"],
                "status": topic["status"],
                "archived_at": topic.get("archived_at"),
                "created_revision": topic.get("created_revision"),
                "updated_revision": topic.get("updated_revision"),
                "entry_refs": [entry["ref"] for entry in topic_entries],
                "entry_count": len(topic_entries),
                "source_sha256": sha256_object(topic),
            }
        )
        for entry in topic_entries:
            topic_data = topics_by_ref.get(entry["topic_ref"], topic)
            section = sections_by_topic_and_code.get(
                (entry["topic_id"], entry["section"])
            )
            if section is None:
                raise AuditExportError(
                    "audit.section_missing",
                    f"Entry 找不到所属 Section: {entry['ref']}",
                )
            focus = focus_by_topic.get(entry["topic_ref"])
            audit_items.append(
                {
                    "audit_id": f"entry:{entry['ref']}",
                    "item_kind": "entry",
                    "space_ref": entry["space_ref"],
                    "topic_ref": entry["topic_ref"],
                    "topic_id": entry["topic_id"],
                    "topic_title": topic_data["title"],
                    "topic_status": topic_data["status"],
                    "topic_archived_at": topic_data.get("archived_at"),
                    "entry_ref": entry["ref"],
                    "entry_id": entry["id"],
                    "key": entry["key"],
                    "section": entry["section"],
                    "section_title": section["title"],
                    "type": entry["type"],
                    "code": entry.get("code"),
                    "title": entry["title"],
                    "status": entry["status"],
                    "parent_ref": entry.get("parent_ref"),
                    "ancestor_refs": ancestors(entry),
                    "child_refs": [
                        child["ref"]
                        for child in children_by_parent.get(entry["id"], [])
                    ],
                    "is_current_focus": bool(
                        focus and focus.get("entry_id") == entry["id"]
                    ),
                    "created_revision": entry.get("created_revision"),
                    "updated_revision": entry.get("updated_revision"),
                    "created_at": entry.get("created_at"),
                    "updated_at": entry.get("updated_at"),
                    "archived_at": entry.get("archived_at"),
                    "origin_entry_id": entry.get("origin_entry_id"),
                    "content": entry.get("content", {}),
                    "relations_from": relations_from.get(entry["id"], []),
                    "relations_to": relations_to.get(entry["id"], []),
                    "source_sha256": sha256_object(entry),
                }
            )

    coverage = validate_audit_coverage(
        topics=topics,
        sections=sections,
        entries=entries,
        relations=relations,
        audit_items=audit_items,
        entries_by_id=entries_by_id,
    )
    return audit_items, coverage


def validate_audit_coverage(
    *,
    topics: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    relations: list[dict[str, Any]],
    audit_items: list[dict[str, Any]],
    entries_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, details: dict[str, Any] | None = None) -> None:
        checks.append({"name": name, "ok": ok, "details": details or {}})

    topic_refs = {topic["ref"] for topic in topics}
    section_keys = {
        (section["topic_id"], section["section"]) for section in sections
    }
    expected_section_keys = {
        (topic["id"], code)
        for topic in topics
        for code in ("C", "G", "P")
    }
    check(
        "section_coverage",
        section_keys == expected_section_keys and len(sections) == len(topics) * 3,
        {
            "expected": len(topics) * 3,
            "actual": len(sections),
        },
    )

    entry_topic_ok = all(entry["topic_ref"] in topic_refs for entry in entries)
    entry_section_ok = all(
        (entry["topic_id"], entry["section"]) in section_keys for entry in entries
    )
    entry_parent_ok = all(
        not entry.get("parent_id") or entry["parent_id"] in entries_by_id
        for entry in entries
    )
    check("entry_topic_links", entry_topic_ok)
    check("entry_section_links", entry_section_ok)
    check("entry_parent_links", entry_parent_ok)

    relation_ok = all(
        relation["from_entry_id"] in entries_by_id
        and relation["to_entry_id"] in entries_by_id
        for relation in relations
    )
    check("relation_endpoints", relation_ok)

    audit_ids = [item["audit_id"] for item in audit_items]
    check(
        "audit_id_unique",
        len(audit_ids) == len(set(audit_ids)),
        {"count": len(audit_ids), "unique": len(set(audit_ids))},
    )
    expected_audit_ids = {f"topic:{topic['ref']}" for topic in topics} | {
        f"entry:{entry['ref']}" for entry in entries
    }
    check(
        "audit_item_coverage",
        set(audit_ids) == expected_audit_ids,
        {
            "missing": sorted(expected_audit_ids - set(audit_ids)),
            "extra": sorted(set(audit_ids) - expected_audit_ids),
        },
    )
    failed = [item["name"] for item in checks if not item["ok"]]
    if failed:
        raise AuditExportError(
            "audit.coverage_failed",
            "审计资源覆盖校验失败",
            details={"failed_checks": failed},
        )
    return {
        "ok": True,
        "checks": checks,
        "counts": {
            "topics": len(topics),
            "sections": len(sections),
            "entries": len(entries),
            "relations": len(relations),
            "audit_items": len(audit_items),
        },
    }


def review_result_fields() -> dict[str, Any]:
    return {
        "review_status": "pending",
        "decision": "pending",
        "verdict": None,
        "evidence": [],
        "targets": [],
        "planlist_update_required": None,
        "write_status": None,
        "notes": "",
        "reviewed_at": None,
        "reviewed_by": None,
    }


def review_check_instruction(claim_kind: str) -> str:
    return {
        "topic": "确认 Topic 范围、当前焦点和 Entry 分组是否适合进入长期同步。",
        "entry": "核查该 Entry 的整体状态和正文是否仍与当前实现一致。",
        "task-objective": "核实任务目标和完成边界是否有源码或运行证据支持。",
        "task-completed": "核实该已完成声明，并记录可复现证据。",
        "task-active": "核实该进行中声明与当前源码状态一致。",
        "task-next": "确认该下一步仍然有效，并识别后续长期资源变更。",
        "task-blocker": "确认阻塞仍存在；若已解除，标记为 PlanList 回修项。",
        "argument-summary": "核实论证摘要依赖的事实与当前实现是否一致。",
        "argument-claim": "逐项核实该论点、理由或反例。",
        "argument-decision": "核实锁定决策是否已落实并记录证据。",
        "argument-constraint": "核实该约束是否被实现和长期资源遵守。",
        "test-description": "确认测试说明覆盖了正确的实现边界。",
        "test-expected": "核实测试预期仍然有效。",
        "test-actual": "复现或查证测试实际结果。",
        "test-evidence": "核对证据来源、结果和哈希是否可追溯。",
        "note-fact": "核实当前状态中的事实仍然成立。",
        "note-scope": "确认短期记忆范围仍然准确。",
        "note-blocker": "确认阻塞条件仍然有效。",
        "extension": "检查 Agent extension 中是否存在需要同步的专业细节。",
    }.get(claim_kind, "核查该计划声明是否与当前实现和长期资源一致。")


def review_base_row(
    audit_item: dict[str, Any],
    *,
    check_id: str,
    row_kind: str,
) -> dict[str, Any]:
    if audit_item["item_kind"] == "topic":
        row = {
            "checklist_schema_version": CHECKLIST_SCHEMA_VERSION,
            "check_id": check_id,
            "row_kind": row_kind,
            "audit_id": audit_item["audit_id"],
            "resource_ref": audit_item["topic_ref"],
            "space_ref": audit_item["space_ref"],
            "topic_ref": audit_item["topic_ref"],
            "topic_title": audit_item["title"],
            "topic_status": audit_item["status"],
            "topic_archived_at": audit_item.get("archived_at"),
            "topic_entry_refs": audit_item.get("entry_refs", []),
            "entry_ref": None,
            "entry_id": None,
            "entry_type": None,
            "entry_title": None,
            "entry_code": None,
            "entry_section": None,
            "plan_status": audit_item["status"],
            "parent_ref": None,
            "ancestor_refs": [],
            "child_refs": [],
            "is_current_focus": False,
            "archived_at": audit_item.get("archived_at"),
            "source_refs": [],
            "related_refs": [],
            "relations_from": [],
            "relations_to": [],
            "entry_content": None,
            "source_sha256": audit_item["source_sha256"],
            "created_revision": audit_item.get("created_revision"),
            "updated_revision": audit_item.get("updated_revision"),
            "updated_at": None,
            "claim_kind": "topic",
            "claim_path": None,
            "claim_text": audit_item["title"],
            "claim_value": audit_item["title"],
            "check_instruction": review_check_instruction("topic"),
            "requires_source_check": False,
        }
    else:
        content = audit_item.get("content") or {}
        row = {
            "checklist_schema_version": CHECKLIST_SCHEMA_VERSION,
            "check_id": check_id,
            "row_kind": row_kind,
            "audit_id": audit_item["audit_id"],
            "resource_ref": audit_item["entry_ref"],
            "space_ref": audit_item["space_ref"],
            "topic_ref": audit_item["topic_ref"],
            "topic_title": audit_item.get("topic_title"),
            "topic_status": audit_item.get("topic_status"),
            "topic_archived_at": audit_item.get("topic_archived_at"),
            "topic_entry_refs": [],
            "entry_ref": audit_item["entry_ref"],
            "entry_id": audit_item["entry_id"],
            "entry_type": audit_item["type"],
            "entry_title": audit_item["title"],
            "entry_code": audit_item.get("code"),
            "entry_section": audit_item["section"],
            "plan_status": audit_item["status"],
            "parent_ref": audit_item.get("parent_ref"),
            "ancestor_refs": audit_item.get("ancestor_refs", []),
            "child_refs": audit_item.get("child_refs", []),
            "is_current_focus": bool(audit_item.get("is_current_focus")),
            "archived_at": audit_item.get("archived_at"),
            "source_refs": content.get("source_refs", []),
            "related_refs": content.get("related_refs", []),
            "relations_from": audit_item.get("relations_from", []),
            "relations_to": audit_item.get("relations_to", []),
            "entry_content": content,
            "source_sha256": audit_item["source_sha256"],
            "created_revision": audit_item.get("created_revision"),
            "updated_revision": audit_item.get("updated_revision"),
            "updated_at": audit_item.get("updated_at"),
            "claim_kind": audit_item["type"],
            "claim_path": None,
            "claim_text": content.get("text", ""),
            "claim_value": content.get("text", ""),
            "check_instruction": review_check_instruction("entry"),
            "requires_source_check": audit_item["type"] == "note",
        }
    row.update(review_result_fields())
    return row


def add_review_claim(
    rows: list[dict[str, Any]],
    base: dict[str, Any],
    *,
    claim_kind: str,
    claim_path: str,
    claim_value: Any,
) -> None:
    row = dict(base)
    row.pop("entry_content", None)
    row.update(
        {
            "check_id": (
                f"CHECK:claim:{base['entry_ref']}:{claim_path}"
            ),
            "row_kind": "claim",
            "claim_kind": claim_kind,
            "claim_path": claim_path,
            "claim_text": (
                claim_value
                if isinstance(claim_value, str)
                else canonical_json(claim_value)
            ),
            "claim_value": claim_value,
            "check_instruction": review_check_instruction(claim_kind),
            "requires_source_check": True,
        }
    )
    row.update(review_result_fields())
    rows.append(row)


def build_review_sheet(audit_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in audit_items:
        if item["item_kind"] == "topic":
            rows.append(
                review_base_row(
                    item,
                    check_id=f"CHECK:topic:{item['topic_ref']}",
                    row_kind="topic",
                )
            )
            continue

        entry_check_id = f"CHECK:entry:{item['entry_ref']}"
        entry_row = review_base_row(
            item,
            check_id=entry_check_id,
            row_kind="entry",
        )
        rows.append(entry_row)

        content = item.get("content") or {}
        data = content.get("data") or {}
        entry_type = item["type"]
        if content.get("text"):
            claim_kind = {
                "task": "task-objective",
                "argument": "argument-summary",
                "test": "test-description",
                "note": "entry",
            }.get(entry_type, "entry")
            add_review_claim(
                rows,
                entry_row,
                claim_kind=claim_kind,
                claim_path="content.text",
                claim_value=content["text"],
            )

        claim_fields: list[tuple[str, str, str]] = []
        if entry_type == "task":
            claim_fields = [
                ("task-completed", "completed", "completed"),
                ("task-active", "active", "active"),
                ("task-next", "next", "next"),
                ("task-blocker", "blockers", "blocker"),
            ]
        elif entry_type == "argument":
            claim_fields = [
                ("argument-claim", "arguments", "argument"),
                ("argument-decision", "decisions", "decision"),
                ("argument-constraint", "constraints", "constraint"),
            ]
        elif entry_type == "note":
            claim_fields = [
                ("note-fact", "facts", "fact"),
                ("note-scope", "scope", "scope"),
                ("note-blocker", "blockers", "blocker"),
            ]

        for claim_kind, field, _label in claim_fields:
            values = data.get(field) or []
            if not isinstance(values, list):
                values = [values]
            for index, value in enumerate(values):
                add_review_claim(
                    rows,
                    entry_row,
                    claim_kind=claim_kind,
                    claim_path=f"content.data.{field}[{index}]",
                    claim_value=value,
                )

        if entry_type == "test":
            for field in ("expected", "actual"):
                value = data.get(field)
                if value not in (None, ""):
                    add_review_claim(
                        rows,
                        entry_row,
                        claim_kind=f"test-{field}",
                        claim_path=f"content.data.{field}",
                        claim_value=value,
                    )
            for index, value in enumerate(data.get("evidence") or []):
                add_review_claim(
                    rows,
                    entry_row,
                    claim_kind="test-evidence",
                    claim_path=f"content.data.evidence[{index}]",
                    claim_value=value,
                )

        extensions = content.get("extensions") or {}
        if extensions:
            add_review_claim(
                rows,
                entry_row,
                claim_kind="extension",
                claim_path="content.extensions",
                claim_value=extensions,
            )
    return rows


def validate_review_coverage(
    audit_items: list[dict[str, Any]],
    review_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, details: dict[str, Any] | None = None) -> None:
        checks.append({"name": name, "ok": ok, "details": details or {}})

    check_ids = [row.get("check_id") for row in review_rows]
    check(
        "review_check_id_unique",
        all(check_ids) and len(check_ids) == len(set(check_ids)),
        {
            "count": len(check_ids),
            "unique": len(set(check_ids)),
        },
    )
    covered_audit_ids = {
        row.get("audit_id") for row in review_rows if row.get("audit_id")
    }
    expected_audit_ids = {item["audit_id"] for item in audit_items}
    check(
        "review_audit_coverage",
        covered_audit_ids == expected_audit_ids,
        {
            "missing": sorted(expected_audit_ids - covered_audit_ids),
            "extra": sorted(covered_audit_ids - expected_audit_ids),
        },
    )
    claim_keys = [
        (row.get("audit_id"), row.get("claim_path"))
        for row in review_rows
        if row.get("row_kind") == "claim"
    ]
    check(
        "review_claim_path_unique",
        len(claim_keys) == len(set(claim_keys)),
        {
            "count": len(claim_keys),
            "unique": len(set(claim_keys)),
        },
    )
    row_kind_counts = Counter(row.get("row_kind") for row in review_rows)
    check(
        "review_row_kinds",
        row_kind_counts["topic"] == len(
            [item for item in audit_items if item["item_kind"] == "topic"]
        )
        and row_kind_counts["entry"] == len(
            [item for item in audit_items if item["item_kind"] == "entry"]
        )
        and row_kind_counts["claim"] >= 0,
        dict(row_kind_counts),
    )
    failed = [item["name"] for item in checks if not item["ok"]]
    if failed:
        raise AuditExportError(
            "audit.review_coverage_failed",
            "核查表覆盖校验失败",
            details={"failed_checks": failed},
        )
    required_source_rows = sum(
        1 for row in review_rows if row.get("requires_source_check")
    )
    return {
        "ok": True,
        "schema_version": CHECKLIST_SCHEMA_VERSION,
        "checks": checks,
        "counts": {
            "rows": len(review_rows),
            "topic_rows": row_kind_counts["topic"],
            "entry_rows": row_kind_counts["entry"],
            "claim_rows": row_kind_counts["claim"],
            "required_source_checks": required_source_rows,
        },
    }


def file_info(path: Path, *, rows: int | None, mutable: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "mutable": mutable,
    }
    if rows is not None:
        result["rows"] = rows
    return result


def verify_existing_bundle(
    bundle: Path,
    *,
    expected_scope: str,
    expected_space_ref: str,
    expected_topic_ref: str | None,
    expected_stage_ref: str | None,
    expected_revision: int,
    expected_extraction_id: str,
) -> dict[str, Any]:
    manifest_path = bundle / "manifest.json"
    if not manifest_path.is_file():
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计目录缺少 manifest.json",
            details={"bundle_path": str(bundle)},
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计 manifest 无法读取",
            details={"bundle_path": str(bundle)},
        ) from error
    identity = {
        "scope": manifest.get("policy", {}).get("scope"),
        "space_ref": manifest.get("space", {}).get("ref"),
        "topic_ref": manifest.get("topic", {}).get("ref"),
        "stage_ref": manifest.get("stage", {}).get("ref"),
        "revision": manifest.get("revision"),
        "extraction_id": manifest.get("extraction", {}).get("id"),
    }
    expected_identity = {
        "scope": expected_scope,
        "space_ref": expected_space_ref,
        "topic_ref": expected_topic_ref,
        "stage_ref": expected_stage_ref,
        "revision": expected_revision,
        "extraction_id": expected_extraction_id,
    }
    if identity != expected_identity:
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计目录身份与当前导出一致性校验失败",
            details={"actual": identity, "expected": expected_identity},
        )
    if manifest.get("coverage", {}).get("ok") is not True:
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计目录 coverage.ok 不为 true",
        )
    files_metadata = manifest.get("files")
    expected_data_files = set(AUDIT_BUNDLE_FILES) - {"manifest.json"}
    if not isinstance(files_metadata, dict) or set(files_metadata) != expected_data_files:
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计 manifest 文件清单不完整或含未知项",
            details={
                "expected": sorted(expected_data_files),
                "actual": sorted(files_metadata) if isinstance(files_metadata, dict) else [],
            },
        )
    actual_bundle_files = {path.name for path in bundle.iterdir() if path.is_file()}
    if actual_bundle_files != set(AUDIT_BUNDLE_FILES):
        raise AuditExportError(
            "existing_bundle_invalid",
            "现有审计目录文件集合不符合标准",
            details={
                "expected": sorted(AUDIT_BUNDLE_FILES),
                "actual": sorted(actual_bundle_files),
            },
        )
    for name, metadata in files_metadata.items():
        path = bundle / name
        if metadata.get("mutable"):
            continue
        if sha256_file(path) != metadata.get("sha256"):
            raise AuditExportError(
                "existing_bundle_invalid",
                f"现有审计文件哈希不一致: {name}",
            )
    return {
        "ok": True,
        "status": "already_exists",
        "bundle_path": str(bundle),
        "bundle_id": manifest["bundle_id"],
        "scope": expected_scope,
        "space_ref": expected_space_ref,
        "topic_ref": expected_topic_ref,
        "stage_ref": expected_stage_ref,
        "revision": manifest["revision"],
        "extraction_id": manifest["extraction"]["id"],
    }


def export_bundle(args: argparse.Namespace) -> dict[str, Any]:
    workspace_path = normalize_path(args.workspace)
    if not workspace_path.is_dir():
        raise AuditExportError(
            "workspace_invalid",
            "workspace 路径不存在或不是目录",
            exit_code=2,
            details={"workspace": str(workspace_path)},
        )
    api = ApiClient(args.api_url)
    workspace = api.get_data("/workspace")
    api_workspace_path = workspace.get("workspace_path")
    if not isinstance(api_workspace_path, str) or not same_path(
        workspace_path, Path(api_workspace_path)
    ):
        raise AuditExportError(
            "workspace_mismatch",
            "PlanList API 不属于指定 workspace",
            exit_code=3,
            details={
                "workspace": str(workspace_path),
                "api_workspace_path": api_workspace_path,
            },
        )
    if workspace.get("schema_version") != 3:
        raise AuditExportError(
            "schema_unsupported",
            "仅支持 PlanList schema 3",
            exit_code=2,
        )

    health = api.get_data("/health")
    if health.get("integrity") != "ok":
        raise AuditExportError(
            "workspace.integrity_failed",
            "PlanList SQLite 完整性检查失败",
        )
    structure_check = api.get_data("/workspace/check")
    if not structure_check.get("structure", {}).get("ok"):
        raise AuditExportError(
            "workspace.structure_invalid",
            "PlanList 结构检查失败",
            details={"structure": structure_check.get("structure")},
        )

    selection = resolve_export_selection(api, args)
    scope = str(selection["scope"])
    space_resource = selection["space"]
    topic_resource = selection.get("topic")
    stage_resource = selection.get("stage")
    space_id = space_resource["id"]
    space_ref = space_resource["ref"]
    topic_ref = (
        str(topic_resource["ref"])
        if isinstance(topic_resource, dict)
        else None
    )
    stage_ref = str(stage_resource["ref"]) if isinstance(stage_resource, dict) else None
    output_root = (
        normalize_path(args.output)
        if args.output
        else workspace_path / "output" / "planlist-audit"
    )
    next_stage: dict[str, Any] | None = None
    stage_sealed_now = False
    context_stages: list[dict[str, Any]] = []
    resource_stages: list[dict[str, Any]] = []

    if scope == "stage":
        if not isinstance(stage_resource, dict) or not stage_ref:
            raise AuditExportError("stage.not_found", "无法确定要封口的 Stage")
        stage_id = str(stage_resource["id"])
        current_revision = int(
            api.get_data(f"/spaces/{space_id}/revision")["revision"]
        )
        stage_status = str(stage_resource.get("status") or "")
        if stage_status == "active":
            if (
                args.expected_revision is not None
                and args.expected_revision != current_revision
            ):
                raise AuditExportError(
                    "revision_mismatch",
                    "expected-revision 与当前 Space revision 不一致",
                    exit_code=2,
                    details={
                        "expected_revision": args.expected_revision,
                        "actual_revision": current_revision,
                    },
                )
            space_key = str(space_ref).removeprefix("SPC:")
            stage_key = str(stage_resource["key"])
            request_id = (
                f"stage-audit-close:{space_key}.{stage_key}:r{current_revision}"
            )
            seal_envelope = api.post_envelope(
                f"/stages/{stage_id}/seal",
                {
                    "request_id": request_id,
                    "expected_revision": current_revision,
                    "create_next": True,
                },
            )
            seal_data = seal_envelope.get("data", {})
            snapshot = seal_data.get("snapshot")
            stage_after = seal_data.get("stage")
            next_stage = seal_data.get("next_stage")
            revision = int(seal_envelope.get("revision", 0))
            stage_sealed_now = True
            if (
                not isinstance(snapshot, dict)
                or not snapshot.get("id")
                or not isinstance(stage_after, dict)
                or not revision
            ):
                raise AuditExportError(
                    "stage.seal_response_invalid",
                    "Stage seal 响应缺少 snapshot、stage 或 revision",
                )
            extraction_id = str(snapshot["id"])
            # 封口会切换 workspace focus 并归档 Topic；清单必须记录封口后的真实状态。
            workspace = api.get_data("/workspace")
            health = api.get_data("/health")
            structure_check = api.get_data("/workspace/check")
            if health.get("integrity") != "ok":
                raise AuditExportError(
                    "workspace.integrity_failed",
                    "阶段封口后 SQLite 完整性检查失败",
                )
            if not structure_check.get("structure", {}).get("ok"):
                raise AuditExportError(
                    "workspace.structure_invalid",
                    "阶段封口后结构检查失败",
                    details={"structure": structure_check.get("structure")},
                )
        elif stage_status == "sealed":
            sealed_revision = stage_resource.get("sealed_revision")
            extraction_id = str(stage_resource.get("sealed_snapshot_id") or "")
            if sealed_revision is None or not extraction_id:
                raise AuditExportError(
                    "stage.snapshot_missing",
                    "已封存 Stage 缺少 sealed_revision 或封存快照",
                )
            revision = int(sealed_revision)
            if (
                args.expected_revision is not None
                and args.expected_revision != revision
            ):
                raise AuditExportError(
                    "revision_mismatch",
                    "expected-revision 与 Stage sealed_revision 不一致",
                    exit_code=2,
                    details={
                        "expected_revision": args.expected_revision,
                        "actual_revision": revision,
                    },
                )
            stage_after = api.get_data(f"/stages/{stage_id}")["stage"]
            snapshot = {
                "id": extraction_id,
                "reused": True,
            }
        else:
            raise AuditExportError(
                "stage.status_invalid",
                "Stage 状态不受支持",
                details={"status": stage_status},
            )
        _, bundle_directory, _ = bundle_identity(
            scope=scope,
            space=space_resource,
            topic=None,
            stage=stage_after,
            revision=revision,
            extraction_id=extraction_id,
        )
        final_bundle = output_root / bundle_directory
        if final_bundle.exists():
            return verify_existing_bundle(
                final_bundle,
                expected_scope=scope,
                expected_space_ref=space_ref,
                expected_topic_ref=None,
                expected_stage_ref=stage_ref,
                expected_revision=revision,
                expected_extraction_id=extraction_id,
            )
    else:
        revision_payload = api.get_data(f"/spaces/{space_id}/revision")
        revision = int(revision_payload["revision"])
        if (
            args.expected_revision is not None
            and args.expected_revision != revision
        ):
            raise AuditExportError(
                "revision_mismatch",
                "expected-revision 与当前 Space revision 不一致",
                exit_code=2,
                details={
                    "expected_revision": args.expected_revision,
                    "actual_revision": revision,
                },
            )
        context_stages = api.get_data(f"/spaces/{space_id}/stages").get(
            "stages", []
        )
        context_stages = sorted(
            context_stages,
            key=lambda stage: (
                stage.get("sequence") or 0,
                stage.get("ref") or "",
            ),
        )
        resource_stages = context_stages
        space_key = str(space_ref).removeprefix("SPC:")
        if scope == "topic":
            topic_key = str(topic_resource["key"])
            request_id = (
                f"audit-topic-preview:{space_key}.{topic_key}:r{revision}"
            )
            extraction_scope = "subtree"
            extraction_filters: dict[str, Any] = {
                "include_archived": True,
                "topic_id": topic_resource["id"],
            }
        else:
            request_id = f"audit-space-preview:{space_key}:r{revision}"
            extraction_scope = "space"
            extraction_filters = {"include_archived": True}
        extract_payload = api.post_envelope(
            f"/spaces/{space_id}/extract",
            {
                "request_id": request_id,
                "expected_revision": revision,
                "scope": extraction_scope,
                "format": "jsonl",
                "filters": extraction_filters,
            },
        )
        snapshot = extract_payload.get("data", {}).get("snapshot")
        if not isinstance(snapshot, dict) or not snapshot.get("id"):
            raise AuditExportError(
                "extraction.response_invalid",
                "extract 响应缺少 snapshot",
            )
        extraction_id = str(snapshot["id"])
        _, bundle_directory, _ = bundle_identity(
            scope=scope,
            space=space_resource,
            topic=topic_resource if isinstance(topic_resource, dict) else None,
            stage=None,
            revision=revision,
            extraction_id=extraction_id,
        )
        final_bundle = output_root / bundle_directory
        if final_bundle.exists():
            return verify_existing_bundle(
                final_bundle,
                expected_scope=scope,
                expected_space_ref=space_ref,
                expected_topic_ref=topic_ref,
                expected_stage_ref=None,
                expected_revision=revision,
                expected_extraction_id=extraction_id,
            )

    manifest_bytes = api.download(f"/extractions/{extraction_id}/manifest")
    zip_bytes = api.download(f"/extractions/{extraction_id}/download")
    try:
        source_manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AuditExportError(
            "extraction.manifest_invalid",
            "提取 manifest 无法解析",
        ) from error
    if not isinstance(source_manifest, dict):
        raise AuditExportError(
            "extraction.manifest_invalid",
            "提取 manifest 顶层不是 object",
        )
    manifest_meta = validate_extraction_manifest(
        source_manifest,
        workspace=workspace,
        revision=revision,
        extraction_id=extraction_id,
        expected_scope=scope,
        expected_topic_id=(
            str(topic_resource["id"])
            if isinstance(topic_resource, dict)
            else None
        ),
        expected_stage_ref=stage_ref,
    )
    zip_info = verify_extraction_zip(zip_bytes, api_manifest=source_manifest)
    if (
        "content_sha256" in snapshot
        and snapshot.get("content_sha256") != manifest_meta.get("content_sha256")
    ):
        raise AuditExportError(
            "extraction.api_content_hash_mismatch",
            "extract API 响应与 manifest content_sha256 不一致",
        )
    if (
        "file_sha256" in snapshot
        and snapshot.get("file_sha256") != manifest_meta.get("file_sha256")
    ):
        raise AuditExportError(
            "extraction.api_file_hash_mismatch",
            "extract API 响应与 manifest file_sha256 不一致",
        )

    space = source_manifest["space"]
    topics = source_manifest.get("topics", [])
    sections = source_manifest.get("sections", [])
    entries = source_manifest.get("entries", [])
    relations = source_manifest.get("relations", [])
    if scope == "topic":
        if len(topics) != 1 or topics[0].get("ref") != topic_ref:
            raise AuditExportError(
                "extraction.topic_mismatch",
                "Topic 审计提取未精确命中所选 Topic",
                details={
                    "expected": topic_ref,
                    "actual": [
                        topic.get("ref")
                        for topic in topics
                        if isinstance(topic, dict)
                    ],
                },
            )

    selected_stage: dict[str, Any] | None = None
    if scope == "stage":
        raw_stage = source_manifest.get("stage")
        if not isinstance(raw_stage, dict):
            raise AuditExportError(
                "extraction.stage_missing",
                "Stage 审计快照缺少 stage 资源",
            )
        selected_stage = {
            **raw_stage,
            "sealed_snapshot_id": extraction_id,
        }
        resource_stages = [selected_stage]
        context_stages = api.get_data(f"/spaces/{space_id}/stages").get(
            "stages", []
        )
        context_stages = sorted(
            context_stages,
            key=lambda stage: (
                stage.get("sequence") or 0,
                stage.get("ref") or "",
            ),
        )
        next_stage = next(
            (
                stage
                for stage in context_stages
                if stage.get("sequence") == int(selected_stage["sequence"]) + 1
            ),
            None,
        )

    if scope == "stage":
        coverage_check_name = "stage_topic_seal_coverage"
        unsealed_topic_refs = [
            topic.get("ref")
            for topic in topics
            if topic.get("archived_at") is None
        ]
        if unsealed_topic_refs:
            raise AuditExportError(
                "audit.topics_not_sealed",
                "阶段封口后仍存在未封存 Topic",
                details={"refs": unsealed_topic_refs},
            )

    resources = build_resource_index(
        workspace=workspace,
        space=space,
        stages=resource_stages,
        topics=topics,
        sections=sections,
        entries=entries,
        relations=relations,
    )
    audit_items, coverage = build_audit_items(
        topics=topics,
        sections=sections,
        entries=entries,
        relations=relations,
    )
    review_sheet = build_review_sheet(audit_items)
    review_metadata = validate_review_coverage(audit_items, review_sheet)
    if scope == "stage":
        coverage["checks"].append(
            {
                "name": coverage_check_name,
                "ok": True,
                "details": {
                    "topics": len(topics),
                    "sealed_topic_refs": [topic["ref"] for topic in topics],
                },
            }
        )
    coverage["checks"].extend(review_metadata["checks"])
    resource_counts = Counter(row["resource_kind"] for row in resources)
    coverage["counts"].update(
        {
            "workspace": resource_counts["workspace"],
            "space": resource_counts["space"],
            "stages": resource_counts["stage"],
            "topics": resource_counts["topic"],
            "sections": resource_counts["section"],
            "entries": resource_counts["entry"],
            "relations": resource_counts["relation"],
            "review_items": len(review_sheet),
        }
    )

    output_root.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(
        tempfile.mkdtemp(prefix=f".{final_bundle.name}.tmp-", dir=output_root)
    )
    try:
        write_jsonl(temp_dir / "resource-index.jsonl", resources)
        write_jsonl(temp_dir / "audit-items.jsonl", audit_items)
        write_jsonl(temp_dir / "review-sheet.jsonl", review_sheet)
        (temp_dir / "source-extraction.zip").write_bytes(zip_bytes)
        files = {
            "resource-index.jsonl": file_info(
                temp_dir / "resource-index.jsonl",
                rows=len(resources),
            ),
            "audit-items.jsonl": file_info(
                temp_dir / "audit-items.jsonl",
                rows=len(audit_items),
            ),
            "review-sheet.jsonl": file_info(
                temp_dir / "review-sheet.jsonl",
                rows=len(review_sheet),
                mutable=True,
            ),
            "source-extraction.zip": file_info(
                temp_dir / "source-extraction.zip",
                rows=None,
            ),
        }
        bundle_id, _, _ = bundle_identity(
            scope=scope,
            space=space,
            topic=topic_resource if isinstance(topic_resource, dict) else None,
            stage=selected_stage,
            revision=revision,
            extraction_id=extraction_id,
        )
        policy: dict[str, Any] = {
            "scope": scope,
            "format": "jsonl",
            "include_archived": True,
            "final": scope == "stage",
            "lifecycle_effect": (
                "seal_stage_and_topics" if scope == "stage" else "none"
            ),
        }
        if scope == "topic":
            policy["topic_ref"] = topic_ref
        if scope == "stage":
            policy["stage_ref"] = stage_ref
        manifest = {
            "audit_schema_version": AUDIT_SCHEMA_VERSION,
            "generator": {
                "name": "plan-list-audit-export",
                "version": GENERATOR_VERSION,
                "skill_version": SKILL_VERSION,
            },
            "bundle_id": bundle_id,
            "generated_at": now_iso(),
            "workspace": workspace,
            "space": space,
            **(
                {"topic": topics[0]}
                if scope == "topic"
                else {}
            ),
            **(
                {"stage": selected_stage}
                if scope == "stage" and selected_stage is not None
                else {}
            ),
            "revision": revision,
            "policy": policy,
            "health": health,
            "structure_check": structure_check,
            "context": {
                "stages": context_stages,
                "workspace_focus": workspace.get("focus"),
                "workspace_focus_ref": workspace.get("focus_ref"),
            },
            "extraction": {
                "id": extraction_id,
                "reused": bool(snapshot.get("reused")),
                "content_sha256": manifest_meta["content_sha256"],
                "file_sha256": manifest_meta["file_sha256"],
                "source_zip_sha256": zip_info["sha256"],
                "source_zip_bytes": zip_info["bytes"],
                "topic_count": manifest_meta["topic_count"],
                "entry_count": manifest_meta["entry_count"],
                "relation_count": manifest_meta["relation_count"],
            },
            "coverage": coverage,
            "review": review_metadata,
            "files": files,
        }
        if scope == "stage":
            manifest["closure"] = {
                "final": True,
                "stage_sealed": True,
                "topics_sealed": True,
                "sealed_revision": revision,
                "sealed_at": (
                    selected_stage.get("sealed_at")
                    if selected_stage is not None
                    else None
                ),
                "sealed_topic_refs": [topic["ref"] for topic in topics],
                "next_stage_ref": (
                    next_stage.get("ref")
                    if isinstance(next_stage, dict)
                    else None
                ),
                "stage_sealed_now": stage_sealed_now,
            }
        write_json(temp_dir / "manifest.json", manifest)
        os.replace(temp_dir, final_bundle)
    except BaseException:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    return {
        "ok": True,
        "status": "created",
        "bundle_path": str(final_bundle),
        "bundle_id": bundle_id,
        "scope": scope,
        "space_ref": space_ref,
        "topic_ref": topic_ref,
        "stage_ref": stage_ref,
        "stage_sealed_now": stage_sealed_now,
        "sealed_topic_refs": (
            [topic["ref"] for topic in topics] if scope == "stage" else []
        ),
        "next_stage_ref": (
            next_stage.get("ref")
            if isinstance(next_stage, dict)
            else None
        ),
        "revision": revision,
        "extraction_id": extraction_id,
        "files": files,
        "coverage": coverage,
        "review": review_metadata,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Export a complete PlanList audit bundle. The default and formal "
            "mode closes one active Stage, seals all active Topics, creates "
            "the next Stage, and binds the audit bundle to the sealed snapshot. "
            "--topic-ref and --space-ref are read-only preview modes."
        ),
    )
    parser.add_argument("--workspace", required=True)
    parser.add_argument(
        "--stage-ref",
        help=(
            "STG:<space>.<stage>; formal stage closure. Reuse a sealed Stage "
            "snapshot when the Stage is already sealed. When omitted without "
            "a preview selector, a unique active Stage is selected."
        ),
    )
    parser.add_argument(
        "--topic-ref",
        help=(
            "TOP:<space>.<topic>; read-only preview export of one Topic. "
            "Never seals the Stage or Topics."
        ),
    )
    parser.add_argument(
        "--space-ref",
        help=(
            "SPC:<space>; read-only preview export of every Topic in the "
            "Space. Never seals the Stage or Topics."
        ),
    )
    parser.add_argument("--output")
    parser.add_argument("--expected-revision", type=int)
    parser.add_argument(
        "--api-url",
        default=os.environ.get("PLANLIST_API_URL", DEFAULT_API),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        result = export_bundle(args)
    except AuditExportError as error:
        print(json.dumps(error.payload(), ensure_ascii=False, indent=2))
        return error.exit_code
    except Exception as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "audit.internal_error",
                        "message": str(error),
                        "details": {},
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
