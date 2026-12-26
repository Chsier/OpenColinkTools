#!/usr/bin/env python3
"""Verify a published PlanList audit bundle without using the live API."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import export_audit_bundle as exporter  # noqa: E402


class VerificationError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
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


def require(
    condition: bool,
    code: str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
) -> None:
    if not condition:
        raise VerificationError(code, message, details=details)


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise VerificationError(
            "audit_verify.json_invalid",
            f"无法读取 JSON: {path.name}",
            details={"path": str(path), "error": str(error)},
        ) from error
    require(
        isinstance(value, dict),
        "audit_verify.json_invalid",
        f"JSON 顶层必须是 object: {path.name}",
    )
    return value


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise VerificationError(
            "audit_verify.jsonl_invalid",
            f"无法读取 JSONL: {path.name}",
            details={"path": str(path), "error": str(error)},
        ) from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise VerificationError(
                "audit_verify.jsonl_invalid",
                f"JSONL 行无法解析: {path.name}:{line_number}",
                details={"line": line_number, "error": str(error)},
            ) from error
        require(
            isinstance(row, dict),
            "audit_verify.jsonl_invalid",
            f"JSONL 行必须是 object: {path.name}:{line_number}",
        )
        rows.append(row)
    return rows


def add_check(
    checks: list[dict[str, Any]],
    check_id: str,
    *,
    details: dict[str, Any] | None = None,
) -> None:
    checks.append({"id": check_id, "ok": True, "details": details or {}})


def verify_bundle(
    bundle: Path,
    *,
    expected_workspace: Path | None = None,
    require_review_complete: bool = False,
) -> dict[str, Any]:
    bundle = bundle.expanduser().resolve()
    require(
        bundle.is_dir(),
        "audit_verify.bundle_missing",
        "审计包目录不存在",
        details={"bundle_path": str(bundle)},
    )
    checks: list[dict[str, Any]] = []

    actual_files = {
        path.name for path in bundle.iterdir() if path.is_file()
    }
    expected_files = set(exporter.AUDIT_BUNDLE_FILES)
    require(
        actual_files == expected_files,
        "audit_verify.file_set_invalid",
        "审计包文件集合不符合标准",
        details={
            "expected": sorted(expected_files),
            "actual": sorted(actual_files),
        },
    )
    add_check(checks, "bundle_file_set")

    manifest_path = bundle / "manifest.json"
    manifest = load_json(manifest_path)
    require(
        manifest.get("audit_schema_version")
        == exporter.AUDIT_SCHEMA_VERSION,
        "audit_verify.schema_unsupported",
        "审计包 schema 不受支持",
        details={
            "expected": exporter.AUDIT_SCHEMA_VERSION,
            "actual": manifest.get("audit_schema_version"),
        },
    )
    require(
        bool(manifest.get("bundle_id")),
        "audit_verify.identity_invalid",
        "manifest 缺少 bundle_id",
    )
    add_check(
        checks,
        "manifest_identity",
        details={
            "bundle_id": manifest["bundle_id"],
            "generator": manifest.get("generator"),
        },
    )

    workspace = manifest.get("workspace")
    require(
        isinstance(workspace, dict),
        "audit_verify.identity_invalid",
        "manifest 缺少 workspace",
    )
    workspace_path = workspace.get("workspace_path")
    require(
        isinstance(workspace_path, str),
        "audit_verify.identity_invalid",
        "manifest workspace_path 无效",
    )
    if expected_workspace is not None:
        expected = expected_workspace.expanduser().resolve()
        require(
            exporter.same_path(expected, Path(workspace_path)),
            "audit_verify.workspace_mismatch",
            "审计包 workspace 与期望值不一致",
            details={
                "expected": str(expected),
                "actual": workspace_path,
            },
        )
    add_check(
        checks,
        "workspace_identity",
        details={
            "workspace_path": workspace_path,
            "schema_version": workspace.get("schema_version"),
        },
    )

    policy = manifest.get("policy")
    require(
        isinstance(policy, dict),
        "audit_verify.selection_invalid",
        "manifest 缺少 policy",
    )
    scope = policy.get("scope")
    require(
        scope in {"topic", "space", "stage"},
        "audit_verify.selection_invalid",
        "审计包 scope 必须是 topic、space 或 stage",
        details={"actual": scope},
    )
    space = manifest.get("space")
    require(
        isinstance(space, dict) and isinstance(space.get("ref"), str),
        "audit_verify.selection_invalid",
        "manifest 缺少 space",
    )
    selected_topic = manifest.get("topic")
    selected_stage = manifest.get("stage")
    if scope == "topic":
        require(
            isinstance(selected_topic, dict)
            and selected_topic.get("ref") == policy.get("topic_ref")
            and selected_topic.get("space_ref") == space["ref"],
            "audit_verify.selection_invalid",
            "Topic 审计包的选择身份不一致",
            details={
                "policy_topic_ref": policy.get("topic_ref"),
                "topic": selected_topic,
                "space_ref": space["ref"],
            },
        )
        require(
            selected_stage is None,
            "audit_verify.selection_invalid",
            "Topic 审计包不应声明 Stage",
        )
        require(
            policy.get("final") is False
            and policy.get("lifecycle_effect") == "none",
            "audit_verify.selection_invalid",
            "Topic 审计包必须是只读预览，不得触发封存",
        )
    elif scope == "stage":
        require(
            isinstance(selected_stage, dict)
            and selected_stage.get("ref") == policy.get("stage_ref")
            and selected_stage.get("space_ref") == space["ref"]
            and selected_stage.get("status") == "sealed"
            and selected_stage.get("sealed_revision") == manifest.get("revision"),
            "audit_verify.selection_invalid",
            "Stage 审计包的封存身份不一致",
            details={
                "policy_stage_ref": policy.get("stage_ref"),
                "stage": selected_stage,
                "space_ref": space["ref"],
            },
        )
        require(
            selected_topic is None,
            "audit_verify.selection_invalid",
            "Stage 审计包不应声明单个顶层 Topic",
        )
        require(
            policy.get("final") is True
            and policy.get("lifecycle_effect") == "seal_stage_and_topics",
            "audit_verify.selection_invalid",
            "Stage 审计包必须声明阶段与主题封存语义",
        )
    else:
        require(
            selected_topic is None,
            "audit_verify.selection_invalid",
            "Space 审计包不应声明单个 Topic",
        )
        require(
            selected_stage is None,
            "audit_verify.selection_invalid",
            "Space 审计包不应声明 Stage",
        )
        require(
            policy.get("final") is False
            and policy.get("lifecycle_effect") == "none",
            "audit_verify.selection_invalid",
            "Space 审计包必须是只读预览，不得触发封存",
        )
    add_check(
        checks,
        "selection_identity",
        details={
            "scope": scope,
            "space_ref": space["ref"],
            "topic_ref": (
                selected_topic.get("ref")
                if isinstance(selected_topic, dict)
                else None
            ),
            "stage_ref": (
                selected_stage.get("ref")
                if isinstance(selected_stage, dict)
                else None
            ),
        },
    )

    coverage = manifest.get("coverage")
    require(
        isinstance(coverage, dict),
        "audit_verify.coverage_invalid",
        "manifest 缺少 coverage",
    )
    require(
        coverage.get("ok") is True,
        "audit_verify.coverage_invalid",
        "manifest coverage.ok 不为 true",
    )
    coverage_checks = coverage.get("checks")
    require(
        isinstance(coverage_checks, list)
        and coverage_checks
        and all(
            isinstance(item, dict) and item.get("ok") is True
            for item in coverage_checks
        ),
        "audit_verify.coverage_invalid",
        "manifest coverage checks 未全部通过",
        details={"checks": coverage_checks},
    )
    add_check(
        checks,
        "coverage_checks",
        details={"count": len(coverage_checks)},
    )

    files = manifest.get("files")
    expected_data_files = expected_files - {"manifest.json"}
    require(
        isinstance(files, dict)
        and set(files) == expected_data_files,
        "audit_verify.file_manifest_invalid",
        "manifest 文件清单不完整或含未知项",
        details={
            "expected": sorted(expected_data_files),
            "actual": sorted(files) if isinstance(files, dict) else [],
        },
    )
    for name in sorted(expected_data_files - {"review-sheet.jsonl"}):
        metadata = files[name]
        path = bundle / name
        require(
            path.is_file(),
            "audit_verify.file_missing",
            f"缺少审计文件: {name}",
        )
        require(
            path.stat().st_size == metadata.get("bytes"),
            "audit_verify.file_size_mismatch",
            f"审计文件大小不一致: {name}",
        )
        require(
            exporter.sha256_file(path) == metadata.get("sha256"),
            "audit_verify.file_hash_mismatch",
            f"审计文件哈希不一致: {name}",
        )
    review_metadata = files["review-sheet.jsonl"]
    manifest_review = manifest.get("review")
    require(
        isinstance(manifest_review, dict)
        and manifest_review.get("ok") is True
        and manifest_review.get("schema_version")
        == exporter.CHECKLIST_SCHEMA_VERSION,
        "audit_verify.review_contract_invalid",
        "manifest review 契约无效",
    )
    require(
        manifest_review.get("counts", {}).get("rows")
        == review_metadata.get("rows"),
        "audit_verify.review_contract_invalid",
        "manifest review 行数与 review-sheet 文件不一致",
    )
    require(
        review_metadata.get("mutable") is True,
        "audit_verify.file_manifest_invalid",
        "review-sheet.jsonl 必须标记为可变文件",
    )
    require(
        (bundle / "review-sheet.jsonl").is_file(),
        "audit_verify.file_missing",
        "缺少 review-sheet.jsonl",
    )
    add_check(
        checks,
        "immutable_files",
        details={
            "files": sorted(expected_data_files - {"review-sheet.jsonl"})
        },
    )

    source_zip = bundle / "source-extraction.zip"
    extraction = manifest.get("extraction")
    require(
        isinstance(extraction, dict) and extraction.get("id"),
        "audit_verify.identity_invalid",
        "manifest 缺少 extraction 身份",
    )
    require(
        exporter.sha256_file(source_zip)
        == extraction.get("source_zip_sha256"),
        "audit_verify.source_zip_hash_mismatch",
        "source-extraction.zip 哈希与 manifest 不一致",
    )
    require(
        source_zip.stat().st_size == extraction.get("source_zip_bytes"),
        "audit_verify.source_zip_size_mismatch",
        "source-extraction.zip 大小与 manifest 不一致",
    )

    try:
        with zipfile.ZipFile(source_zip) as archive:
            members = sorted(archive.namelist())
            require(
                set(members)
                == set(exporter.JSONL_FILES) | {"manifest.json"},
                "audit_verify.source_zip_members_invalid",
                "source-extraction.zip 成员不符合标准",
                details={"members": members},
            )
            source_manifest = json.loads(
                archive.read("manifest.json").decode("utf-8")
            )
    except (
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
    ) as error:
        raise VerificationError(
            "audit_verify.source_zip_invalid",
            "source-extraction.zip 无法验证",
            details={"error": str(error)},
        ) from error
    require(
        isinstance(source_manifest, dict),
        "audit_verify.source_zip_invalid",
        "source extraction manifest 顶层不是 object",
    )

    try:
        manifest_meta = exporter.validate_extraction_manifest(
            source_manifest,
            workspace=workspace,
            revision=int(manifest["revision"]),
            extraction_id=str(extraction["id"]),
            expected_scope=str(scope),
            expected_topic_id=(
                str(selected_topic["id"])
                if scope == "topic"
                else None
            ),
            expected_stage_ref=(
                str(selected_stage["ref"])
                if isinstance(selected_stage, dict)
                else None
            ),
        )
        zip_info = exporter.verify_extraction_zip(
            source_zip.read_bytes(),
            api_manifest=source_manifest,
        )
    except exporter.AuditExportError as error:
        raise VerificationError(
            f"audit_verify.{error.code}",
            error.message,
            details=error.details,
        ) from error
    require(
        zip_info["sha256"] == extraction.get("source_zip_sha256"),
        "audit_verify.source_zip_hash_mismatch",
        "独立重算的 source ZIP 哈希不一致",
    )
    for field in ("content_sha256", "file_sha256"):
        require(
            manifest_meta.get(field) == extraction.get(field),
            "audit_verify.source_manifest_mismatch",
            f"source manifest {field} 不一致",
        )
    add_check(
        checks,
        "source_extraction",
        details={
            "extraction_id": extraction["id"],
            "revision": manifest["revision"],
            "members": members,
        },
    )

    topics = source_manifest.get("topics", [])
    sections = source_manifest.get("sections", [])
    entries = source_manifest.get("entries", [])
    relations = source_manifest.get("relations", [])
    require(
        isinstance(topics, list)
        and isinstance(sections, list)
        and isinstance(entries, list)
        and isinstance(relations, list),
        "audit_verify.source_manifest_mismatch",
        "source manifest 资源数组无效",
    )
    require(
        len(sections) == len(topics) * 3,
        "audit_verify.source_manifest_mismatch",
        "source Section 数量不等于 Topic × 3",
    )
    if scope == "topic":
        require(
            len(topics) == 1
            and topics[0].get("ref") == selected_topic.get("ref"),
            "audit_verify.source_manifest_mismatch",
            "Topic 审计包未精确包含所选 Topic",
            details={
                "expected": selected_topic.get("ref"),
                "actual": [
                    topic.get("ref")
                    for topic in topics
                    if isinstance(topic, dict)
                ],
            },
        )
    topic_by_ref = {
        item.get("ref"): item for item in topics if isinstance(item, dict)
    }
    entry_by_ref = {
        item.get("ref"): item for item in entries if isinstance(item, dict)
    }
    require(
        len(topic_by_ref) == len(topics),
        "audit_verify.source_manifest_mismatch",
        "source Topic ref 不唯一",
    )
    require(
        len(entry_by_ref) == len(entries),
        "audit_verify.source_manifest_mismatch",
        "source Entry ref 不唯一",
    )
    add_check(
        checks,
        "source_resources",
        details={
            "topics": len(topics),
            "sections": len(sections),
            "entries": len(entries),
            "relations": len(relations),
        },
    )
    if scope == "stage":
        closure = manifest.get("closure")
        topic_refs = [
            item.get("ref") for item in topics if isinstance(item, dict)
        ]
        require(
            isinstance(closure, dict)
            and closure.get("final") is True
            and closure.get("stage_sealed") is True
            and closure.get("topics_sealed") is True
            and closure.get("sealed_revision") == manifest.get("revision")
            and closure.get("sealed_topic_refs") == topic_refs,
            "audit_verify.stage_closure_invalid",
            "Stage 封口信息与快照 Topic 集合不一致",
        )
        require(
            all(
                isinstance(item, dict) and item.get("archived_at") is not None
                for item in topics
            ),
            "audit_verify.stage_topics_not_sealed",
            "Stage 审计快照包含未封存 Topic",
        )
        add_check(
            checks,
            "stage_closure",
            details={
                "stage_ref": selected_stage.get("ref"),
                "sealed_revision": manifest.get("revision"),
                "sealed_topics": len(topic_refs),
                "next_stage_ref": closure.get("next_stage_ref"),
            },
        )

    resource_path = bundle / "resource-index.jsonl"
    resources = load_jsonl(resource_path)
    require(
        len(resources) == files["resource-index.jsonl"].get("rows"),
        "audit_verify.row_count_mismatch",
        "resource-index.jsonl 行数不一致",
    )
    resource_ids = [row.get("resource_id") for row in resources]
    require(
        all(resource_ids)
        and len(resource_ids) == len(set(resource_ids)),
        "audit_verify.resource_id_invalid",
        "resource_id 缺失或重复",
    )
    for row in resources:
        require(
            row.get("source_sha256")
            == exporter.sha256_object(row.get("source")),
            "audit_verify.resource_hash_mismatch",
            f"资源 source_sha256 不一致: {row.get('resource_id')}",
        )
    resource_counts = Counter(
        row.get("resource_kind") for row in resources
    )
    counts = coverage.get("counts", {})
    expected_counts = {
        "workspace": counts.get("workspace"),
        "space": counts.get("space"),
        "stage": counts.get("stages"),
        "topic": counts.get("topics"),
        "section": counts.get("sections"),
        "entry": counts.get("entries"),
        "relation": counts.get("relations"),
    }
    for kind, expected in expected_counts.items():
        require(
            resource_counts[kind] == expected,
            "audit_verify.resource_count_mismatch",
            f"资源计数不一致: {kind}",
            details={
                "expected": expected,
                "actual": resource_counts[kind],
            },
        )
    add_check(
        checks,
        "resource_index",
        details={"rows": len(resources), "counts": dict(resource_counts)},
    )

    audit_path = bundle / "audit-items.jsonl"
    audit_items = load_jsonl(audit_path)
    require(
        len(audit_items) == files["audit-items.jsonl"].get("rows"),
        "audit_verify.row_count_mismatch",
        "audit-items.jsonl 行数不一致",
    )
    audit_ids = [row.get("audit_id") for row in audit_items]
    require(
        all(audit_ids) and len(audit_ids) == len(set(audit_ids)),
        "audit_verify.audit_id_invalid",
        "audit_id 缺失或重复",
    )
    expected_audit_ids = {
        *(f"topic:{ref}" for ref in topic_by_ref),
        *(f"entry:{ref}" for ref in entry_by_ref),
    }
    require(
        set(audit_ids) == expected_audit_ids,
        "audit_verify.audit_coverage_invalid",
        "audit items 未与 source Topic/Entry 一一对应",
        details={
            "missing": sorted(expected_audit_ids - set(audit_ids)),
            "extra": sorted(set(audit_ids) - expected_audit_ids),
        },
    )
    for row in audit_items:
        item_kind = row.get("item_kind")
        ref = (
            row.get("topic_ref")
            if item_kind == "topic"
            else row.get("entry_ref")
        )
        source = (
            topic_by_ref.get(ref)
            if item_kind == "topic"
            else entry_by_ref.get(ref)
        )
        require(
            isinstance(source, dict),
            "audit_verify.audit_coverage_invalid",
            f"audit item 无对应 source: {row.get('audit_id')}",
        )
        require(
            row.get("source_sha256") == exporter.sha256_object(source),
            "audit_verify.audit_source_hash_mismatch",
            f"audit source_sha256 不一致: {row.get('audit_id')}",
        )
    add_check(
        checks,
        "audit_items",
        details={"rows": len(audit_items), "unique": len(set(audit_ids))},
    )

    review_rows = load_jsonl(bundle / "review-sheet.jsonl")
    require(
        len(review_rows) == review_metadata.get("rows"),
        "audit_verify.row_count_mismatch",
        "review-sheet.jsonl 行数不一致",
    )
    expected_review_rows = exporter.build_review_sheet(audit_items)
    require(
        [row.get("check_id") for row in review_rows]
        == [row.get("check_id") for row in expected_review_rows],
        "audit_verify.review_alignment_invalid",
        "review sheet 的 check_id、顺序或覆盖范围不一致",
        details={
            "missing": sorted(
                {row["check_id"] for row in expected_review_rows}
                - {row.get("check_id") for row in review_rows}
            ),
            "extra": sorted(
                {row.get("check_id") for row in review_rows}
                - {row["check_id"] for row in expected_review_rows}
            ),
        },
    )
    mutable_fields = set(exporter.review_result_fields())
    for expected_row, actual_row in zip(
        expected_review_rows,
        review_rows,
        strict=True,
    ):
        require(
            set(actual_row) == set(expected_row),
            "audit_verify.review_alignment_invalid",
            f"review 字段集合不一致: {actual_row.get('check_id')}",
            details={
                "missing": sorted(set(expected_row) - set(actual_row)),
                "extra": sorted(set(actual_row) - set(expected_row)),
            },
        )
        immutable_expected = {
            key: value
            for key, value in expected_row.items()
            if key not in mutable_fields
        }
        immutable_actual = {
            key: value
            for key, value in actual_row.items()
            if key not in mutable_fields
        }
        require(
            immutable_actual == immutable_expected,
            "audit_verify.review_alignment_invalid",
            f"review 身份或计划内容被改写: {actual_row.get('check_id')}",
            details={
                "check_id": actual_row.get("check_id"),
                "mismatched_fields": sorted(
                    key
                    for key in set(immutable_expected) | set(immutable_actual)
                    if immutable_expected.get(key) != immutable_actual.get(key)
                ),
            },
        )
        require(
            actual_row.get("review_status")
            in exporter.REVIEW_STATUS_VALUES,
            "audit_verify.review_value_invalid",
            f"review_status 无效: {actual_row.get('check_id')}",
        )
        require(
            actual_row.get("decision") in exporter.REVIEW_DECISION_VALUES,
            "audit_verify.review_value_invalid",
            f"decision 无效: {actual_row.get('check_id')}",
        )
        require(
            actual_row.get("verdict") is None
            or actual_row.get("verdict") in exporter.REVIEW_VERDICT_VALUES,
            "audit_verify.review_value_invalid",
            f"verdict 无效: {actual_row.get('check_id')}",
        )
        require(
            isinstance(actual_row.get("evidence"), list),
            "audit_verify.review_value_invalid",
            f"evidence 必须是数组: {actual_row.get('check_id')}",
        )
        require(
            isinstance(actual_row.get("targets"), list),
            "audit_verify.review_value_invalid",
            f"targets 必须是数组: {actual_row.get('check_id')}",
        )
        require(
            actual_row.get("planlist_update_required") is None
            or isinstance(actual_row.get("planlist_update_required"), bool),
            "audit_verify.review_value_invalid",
            f"planlist_update_required 必须是布尔值或 null: "
            f"{actual_row.get('check_id')}",
        )
        require(
            actual_row.get("write_status") is None
            or actual_row.get("write_status")
            in exporter.REVIEW_WRITE_STATUS_VALUES,
            "audit_verify.review_value_invalid",
            f"write_status 无效: {actual_row.get('check_id')}",
        )

    def row_review_complete(row: dict[str, Any]) -> bool:
        if row.get("review_status") != "done":
            return False
        if row.get("decision") == "pending" or row.get("verdict") is None:
            return False
        if row.get("planlist_update_required") is None:
            return False
        if row.get("requires_source_check") and not (
            row.get("evidence") or str(row.get("notes") or "").strip()
        ):
            return False
        if row.get("targets") and row.get("write_status") not in {
            "written",
            "verified",
        }:
            return False
        return True

    incomplete_review_ids = [
        row["check_id"]
        for row in review_rows
        if not row_review_complete(row)
    ]
    review_complete = not incomplete_review_ids
    if require_review_complete and not review_complete:
        raise VerificationError(
            "audit_verify.review_incomplete",
            "review sheet 尚未完成全部核查项",
            details={
                "incomplete_count": len(incomplete_review_ids),
                "incomplete_check_ids": incomplete_review_ids,
            },
        )
    add_check(
        checks,
        "review_contract",
        details={
            "rows": len(review_rows),
            "schema_version": exporter.CHECKLIST_SCHEMA_VERSION,
            "complete": review_complete,
            "incomplete": len(incomplete_review_ids),
        },
    )

    require(
        counts.get("audit_items") == len(audit_items)
        and counts.get("review_items") == len(review_rows),
        "audit_verify.row_count_mismatch",
        "coverage.counts 与 audit/review 行数不一致",
    )
    add_check(
        checks,
        "coverage_counts",
        details={
            "audit_items": len(audit_items),
            "review_items": len(review_rows),
        },
    )

    return {
        "ok": True,
        "verifier": "plan-list-audit-verify",
        "verifier_version": "1.3.0",
        "bundle_path": str(bundle),
        "bundle_id": manifest["bundle_id"],
        "scope": scope,
        "space_ref": space["ref"],
        "topic_ref": (
            selected_topic.get("ref")
            if isinstance(selected_topic, dict)
            else None
        ),
        "stage_ref": (
            selected_stage.get("ref")
            if isinstance(selected_stage, dict)
            else None
        ),
        "revision": manifest["revision"],
        "extraction_id": extraction["id"],
        "manifest_sha256": exporter.sha256_file(manifest_path),
        "source_zip_sha256": zip_info["sha256"],
        "content_sha256": manifest_meta["content_sha256"],
        "file_sha256": manifest_meta["file_sha256"],
        "checks_total": len(checks),
        "checks_passed": len(checks),
        "checks": checks,
        "review_complete": review_complete,
        "review_incomplete_count": len(incomplete_review_ids),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify a published PlanList audit bundle offline.",
    )
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--require-review-complete",
        action="store_true",
        help="Fail unless every review-sheet row has a completed verdict.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = verify_bundle(
            args.bundle,
            expected_workspace=args.workspace,
            require_review_complete=args.require_review_complete,
        )
    except VerificationError as error:
        report = error.payload()
        exit_code = 1
    except Exception as error:
        report = {
            "ok": False,
            "error": {
                "code": "audit_verify.internal_error",
                "message": str(error),
                "details": {},
            },
        }
        exit_code = 1
    else:
        exit_code = 0

    if args.output:
        output = args.output.expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        exporter.write_json(output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
