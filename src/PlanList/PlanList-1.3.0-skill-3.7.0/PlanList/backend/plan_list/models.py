"""Stable PlanList constants, validation, and serialization helpers."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable

APP_VERSION = "1.3.0"
SCHEMA_VERSION = 3
CONTENT_SCHEMA_VERSION = 1

SPACE_STATUSES = frozenset({"active", "archived"})
STAGE_STATUSES = frozenset({"active", "sealed"})
TOPIC_STATUSES = frozenset({"open", "active", "blocked", "done", "cancelled"})
ENTRY_STATUSES = TOPIC_STATUSES
EXECUTION_STATUSES = frozenset({"open", "active", "blocked", "done"})
ENTRY_TYPES = frozenset(
    {
        "note",
        "task",
        "argument",
        "test",
    }
)
EXECUTION_ENTRY_TYPES = frozenset({"task", "argument", "test"})
RELATION_TYPES = frozenset(
    {"references", "supports", "contradicts", "depends_on"}
)


@dataclass(frozen=True)
class SectionDefinition:
    role: str
    title: str
    purpose: str
    entry_types: frozenset[str]


SECTIONS = (
    SectionDefinition(
        "C_STATE",
        "当前状态",
        "当前事实、目标、范围和阻塞",
        frozenset({"note"}),
    ),
    SectionDefinition(
        "G_TOPIC",
        "Topic 总控",
        "Topic 级目标、原则、全局论证与测试",
        frozenset({"task", "argument", "test"}),
    ),
    SectionDefinition(
        "P_PROGRESS",
        "推进进度",
        "脚本编号的递归执行计划、论证和测试",
        frozenset({"task", "argument", "test"}),
    ),
)
SECTION_ROLES = tuple(section.role for section in SECTIONS)
SECTION_BY_ROLE = {section.role: section for section in SECTIONS}
SECTION_CODES = ("C", "G", "P")
SECTION_CODE_BY_ROLE = {
    "C_STATE": "C",
    "G_TOPIC": "G",
    "P_PROGRESS": "P",
}
SECTION_ROLE_BY_CODE = {
    code: role for role, code in SECTION_CODE_BY_ROLE.items()
}

SECTION_DATA_DEFAULTS = {
    "C_STATE": {"facts": [], "scope": [], "blockers": []},
    "G_TOPIC": {
        "completed": [],
        "active": [],
        "next": [],
        "blockers": [],
    },
    "P_PROGRESS": {
        "completed": [],
        "active": [],
        "next": [],
        "blockers": [],
    },
    "ARGUMENT": {"arguments": [], "decisions": [], "constraints": []},
    "TEST": {"expected": "", "actual": "", "evidence": []},
}
SECTION_DATA_STRING_FIELDS = {
    "TEST": {"expected", "actual"},
}
IMMUTABLE_ENTRY_FIELDS = frozenset(
    {
        "key",
        "id",
        "public_id",
        "space_id",
        "topic_id",
        "section_id",
        "section_role",
        "section",
        "entry_type",
        "type",
        "argument_code",
        "parent_id",
        "plan_code",
        "sort_key",
        "test_code",
        "created_revision",
        "created_at",
        "origin_entry_id",
        "archived_at",
    }
)
ENTRY_BASE_MUTABLE_FIELDS = frozenset(
    {
        "request_id",
        "expected_revision",
        "title",
        "status",
        "text",
        "source_refs",
        "related_refs",
    }
)
ENTRY_CREATE_FIELDS = frozenset(
    {
        "request_id",
        "expected_revision",
        "key",
        "section_role",
        "entry_type",
        "status",
        "title",
        "content",
        "parent_id",
        "sort_key",
    }
)
PUBLIC_ENTRY_CREATE_FIELDS = frozenset(
    {
        "request_id",
        "expected_revision",
        "key",
        "section",
        "type",
        "status",
        "title",
        "content",
        "parent_id",
    }
)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_PUBLIC_ID_RE = re.compile(r"^[a-z]{2,8}_[a-f0-9]{8,32}$")
_SORT_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_RESOURCE_KEY_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
_REF_RE = re.compile(
    r"^(?P<kind>SPC|STG|TOP|ENT):"
    r"(?P<path>[A-Za-z0-9.-]+)$"
)
_AGENT_NAMESPACE_RE = re.compile(r"^agent\.[a-z][a-z0-9_.-]{1,48}$")
_EXTENSION_FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_GENERATED_TITLE_CODE_RE = re.compile(
    r"^[SGAT]\d+(?:\.\d+)*(?:\b|[·:：-])"
)


class PlanListError(Exception):
    """A stable application error suitable for HTTP and CLI output."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}

    def as_dict(self) -> dict[str, Any]:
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


def new_public_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def validate_request_id(value: Any) -> str:
    text = str(value or "").strip()
    if not _REQUEST_ID_RE.fullmatch(text):
        raise PlanListError(
            "request.invalid_id",
            "request_id 必须为 1-128 位字母、数字或 . _ : -",
        )
    return text


def validate_public_id(value: Any, code: str = "request.invalid_id") -> str:
    text = str(value or "").strip()
    if not _PUBLIC_ID_RE.fullmatch(text):
        raise PlanListError(code, "无效的公开 ID")
    return text


def validate_resource_key(
    value: Any,
    *,
    field: str = "key",
    code: str = "resource.key_invalid",
) -> str:
    key = str(value or "").strip()
    if not _RESOURCE_KEY_RE.fullmatch(key):
        raise PlanListError(
            code,
            f"{field} 必须匹配 ^[a-z][a-z0-9-]{{1,31}}$",
        )
    return key


def space_ref(key: str) -> str:
    return f"SPC:{key}"


def stage_ref(space_key: str, key: str) -> str:
    return f"STG:{space_key}.{key}"


def topic_ref(space_key: str, key: str) -> str:
    return f"TOP:{space_key}.{key}"


def entry_ref(
    space_key: str,
    topic_key: str,
    section_role: str,
    key: str,
) -> str:
    short_role = SECTION_CODE_BY_ROLE.get(section_role, section_role)
    return f"ENT:{space_key}.{topic_key}.{short_role}.{key}"


def parse_resource_ref(value: Any) -> dict[str, str]:
    ref = str(value or "").strip()
    match = _REF_RE.fullmatch(ref)
    if match is None:
        raise PlanListError(
            "ref.invalid",
            "ref 格式无效，应为 SPC:/STG:/TOP:/ENT: 地址",
        )
    kind = match.group("kind")
    parts = match.group("path").split(".")
    expected = {"SPC": 1, "STG": 2, "TOP": 2, "ENT": 4}[kind]
    if len(parts) != expected:
        raise PlanListError(
            "ref.invalid",
            f"{kind} ref 必须包含 {expected} 个路径段",
        )
    key_parts = parts if kind != "ENT" else parts[:2]
    for part in key_parts:
        validate_resource_key(part, field="ref", code="ref.invalid")
    if kind == "ENT":
        if parts[2] not in {"C", "G", "P"}:
            raise PlanListError(
                "ref.invalid",
                "ENT ref 的 Section 段必须是 C/G/P",
            )
        validate_resource_key(parts[3], field="ref", code="ref.invalid")
    return {
        "kind": kind,
        "ref": ref,
        "space_key": parts[0],
        "key": parts[-1],
        **(
            {"stage_key": parts[1]}
            if kind == "STG"
            else {}
        ),
        **(
            {"topic_key": parts[1]}
            if kind in {"TOP", "ENT"}
            else {}
        ),
        **(
            {"section": parts[2]}
            if kind == "ENT"
            else {}
        ),
    }


def validate_resource_ref(value: Any) -> str:
    return parse_resource_ref(value)["ref"]


def parse_json_object(value: Any, field: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PlanListError(f"{field}.invalid", f"{field} 必须是 JSON object")
    return value


def reject_unknown_fields(
    value: dict[str, Any],
    allowed: set[str] | frozenset[str],
    *,
    immutable: set[str] | frozenset[str] = (),
    code: str = "request.unknown_field",
    immutable_code: str = "entry.field_immutable",
) -> None:
    unknown = sorted(set(value) - set(allowed))
    immutable_hit = sorted(set(unknown) & set(immutable))
    if immutable_hit:
        raise PlanListError(
            immutable_code,
            f"字段不可由该 API 修改: {', '.join(immutable_hit)}",
        )
    if unknown:
        raise PlanListError(
            code,
            f"不支持字段: {', '.join(unknown)}",
        )


def _json_size(value: Any, field: str, max_bytes: int) -> None:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise PlanListError(f"{field}.invalid", f"{field} 必须是合法 JSON") from error
    if len(encoded) > max_bytes:
        raise PlanListError(
            f"{field}.too_large",
            f"{field} 不能超过 {max_bytes} 字节",
        )


def section_data_defaults(role: str) -> dict[str, Any]:
    return deepcopy(SECTION_DATA_DEFAULTS[role])


def derive_generated_codes(entries: Iterable[Any]) -> dict[str, dict[int, str]]:
    """Derive G/S, parent-scoped A, and recursive T labels."""
    rows = [
        row
        for row in entries
        if row["archived_at"] is None
        and row["section_role"] in {"G_TOPIC", "P_PROGRESS"}
    ]
    by_section: dict[int, list[Any]] = {}
    for row in rows:
        by_section.setdefault(int(row["section_id"]), []).append(row)

    plan_codes: dict[int, str] = {}
    argument_codes: dict[int, str] = {}
    test_codes: dict[int, str] = {}

    for section_rows in by_section.values():
        role = str(section_rows[0]["section_role"])
        tasks = {
            int(row["id"]): row
            for row in section_rows
            if row["entry_type"] == "task"
        }
        task_children: dict[int | None, list[Any]] = {}
        for entry_id, row in tasks.items():
            parent_id = (
                int(row["parent_id"])
                if row["parent_id"] is not None
                and int(row["parent_id"]) in tasks
                else None
            )
            task_children.setdefault(parent_id, []).append(row)
        for values in task_children.values():
            values.sort(key=lambda row: (row["sort_key"], row["public_id"]))

        root_prefix = "G" if role == "G_TOPIC" else "S"

        def walk_tasks(parent_id: int | None, parent_code: str) -> None:
            for index, row in enumerate(task_children.get(parent_id, []), start=1):
                code = (
                    f"{root_prefix}{index}"
                    if parent_id is None
                    else f"{parent_code}.{index}"
                )
                plan_codes[int(row["id"])] = code
                walk_tasks(int(row["id"]), code)

        walk_tasks(None, "")

        arguments_by_parent: dict[int, list[Any]] = {}
        for row in section_rows:
            if row["entry_type"] != "argument" or row["parent_id"] is None:
                continue
            arguments_by_parent.setdefault(int(row["parent_id"]), []).append(row)
        for parent_id, arguments in arguments_by_parent.items():
            parent_code = plan_codes.get(parent_id)
            if parent_code is None:
                continue
            arguments.sort(key=lambda row: (row["sort_key"], row["public_id"]))
            for index, row in enumerate(arguments, start=1):
                argument_codes[int(row["id"])] = f"{parent_code}.A{index}"

        tests_by_parent: dict[int, list[Any]] = {}
        for row in section_rows:
            if row["entry_type"] != "test" or row["parent_id"] is None:
                continue
            tests_by_parent.setdefault(int(row["parent_id"]), []).append(row)
        for tests in tests_by_parent.values():
            tests.sort(key=lambda row: (row["sort_key"], row["public_id"]))

        def assign_test_codes(parent_id: int, parent_code: str) -> None:
            tests = tests_by_parent.get(parent_id, [])
            for index, row in enumerate(tests, start=1):
                code = f"{parent_code}.T{index}"
                test_codes[int(row["id"])] = code
                assign_test_codes(int(row["id"]), code)

        for parent_id, parent_code in {
            **plan_codes,
            **argument_codes,
        }.items():
            assign_test_codes(parent_id, parent_code)

    return {
        "plan_code": plan_codes,
        "argument_code": argument_codes,
        "test_code": test_codes,
    }


def derive_plan_codes(entries: Iterable[Any]) -> dict[int, str]:
    return derive_generated_codes(entries)["plan_code"]


def validate_section_data(
    role: str,
    value: Any,
    *,
    partial: bool,
    entry_type: str | None = None,
) -> dict[str, Any]:
    data = parse_json_object(value, "entry.data")
    schema_key = (
        "TEST"
        if entry_type == "test"
        else "ARGUMENT"
        if entry_type == "argument"
        else role
    )
    defaults = SECTION_DATA_DEFAULTS[schema_key]
    unknown = sorted(set(data) - set(defaults))
    if unknown:
        raise PlanListError(
            "entry.data_unknown_field",
            f"data 不支持字段: {', '.join(unknown)}",
        )
    result = {} if partial else section_data_defaults(schema_key)
    string_fields = SECTION_DATA_STRING_FIELDS.get(schema_key, set())
    for key, item in data.items():
        if key in string_fields:
            if not isinstance(item, str):
                raise PlanListError(
                    "entry.data_type_invalid",
                    f"data.{key} 必须是字符串",
                )
        elif not isinstance(item, list):
            raise PlanListError(
                "entry.data_type_invalid",
                f"data.{key} 必须是数组",
            )
        _json_size(item, f"entry.data.{key}", 128_000)
        result[key] = item
    return result


def validate_agent_namespace(value: Any) -> str:
    namespace = str(value or "").strip()
    if not _AGENT_NAMESPACE_RE.fullmatch(namespace):
        raise PlanListError(
            "extension.namespace_invalid",
            "namespace 必须匹配 agent.<name>，且只能使用小写字母、数字、. _ -",
        )
    return namespace


def validate_extension_fields(
    value: Any,
    field: str,
    *,
    required: bool,
) -> dict[str, Any]:
    fields = parse_json_object(value, field)
    if required and not fields:
        raise PlanListError(f"{field}.required", f"{field} 不能为空")
    for key in fields:
        if not _EXTENSION_FIELD_RE.fullmatch(key):
            raise PlanListError(
                "extension.field_invalid",
                f"扩展字段名非法: {key}",
            )
    _json_size(fields, field, 256_000)
    return fields


def validate_extension_package(
    value: Any,
    *,
    namespace: str | None = None,
) -> dict[str, Any]:
    package = parse_json_object(value, "extension")
    unknown = sorted(set(package) - {"schema_version", "payload"})
    if unknown:
        raise PlanListError(
            "extension.unknown_field",
            f"extension 包含未知字段: {', '.join(unknown)}",
        )
    version = _optional_int(
        package.get("schema_version"),
        "schema_version",
        "extension.schema_version_invalid",
    )
    if version is None or version < 1:
        raise PlanListError(
            "extension.schema_version_invalid",
            "schema_version 必须是正整数",
        )
    payload = validate_extension_fields(
        package.get("payload", {}),
        "extension.payload",
        required=False,
    )
    result = {"schema_version": version, "payload": payload}
    if namespace is not None:
        result["namespace"] = validate_agent_namespace(namespace)
    return result


def validate_extensions(value: Any) -> dict[str, dict[str, Any]]:
    extensions = parse_json_object(value, "entry.extensions")
    if len(extensions) > 32:
        raise PlanListError("extension.too_many", "单个 Entry 最多 32 个扩展")
    result: dict[str, dict[str, Any]] = {}
    for namespace, package in extensions.items():
        valid_namespace = validate_agent_namespace(namespace)
        result[valid_namespace] = validate_extension_package(package)
    _json_size(result, "entry.extensions", 512_000)
    return result


def _bounded_text(
    value: Any,
    field: str,
    *,
    required: bool = False,
    max_length: int = 4000,
) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise PlanListError(f"{field}.required", f"{field} 不能为空")
    if len(text) > max_length:
        raise PlanListError(
            f"{field}.too_long",
            f"{field} 不能超过 {max_length} 个字符",
        )
    return text


def _optional_int(value: Any, field: str, code: str) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise PlanListError(code, f"{field} 必须是整数") from error


def validate_section_role(value: Any) -> str:
    role = str(value or "").strip().upper()
    if role not in SECTION_BY_ROLE:
        raise PlanListError(
            "entry.section_invalid",
            f"section_role 必须是 {'/'.join(SECTION_ROLES)}",
        )
    return role


def validate_section_code(value: Any) -> str:
    code = str(value or "").strip().upper()
    if code not in SECTION_ROLE_BY_CODE:
        raise PlanListError(
            "entry.section_invalid",
            f"section 必须是 {'/'.join(SECTION_CODES)}",
        )
    return code


def validate_entry_title(role: str, value: Any) -> str:
    title = _bounded_text(
        value,
        "entry.title",
        required=True,
        max_length=300,
    )
    generated = role in {"G_TOPIC", "P_PROGRESS"} and bool(
        _GENERATED_TITLE_CODE_RE.match(title)
    )
    if generated:
        raise PlanListError(
            "entry.title_generated_code_forbidden",
            "G/S/A/T 编号由后端生成，不得写入 Entry 标题",
        )
    return title


def validate_entry_content(
    role: str,
    value: Any,
    entry_type: str | None = None,
) -> dict[str, Any]:
    content = parse_json_object(value, "entry.content")
    unknown = sorted(
        set(content) - {"text", "data", "extensions", "source_refs", "related_refs"}
    )
    if unknown:
        raise PlanListError(
            "entry.content_unknown_field",
            "content 只允许 text/data/extensions/source_refs/related_refs，"
            f"收到: {', '.join(unknown)}",
        )
    text = _bounded_text(content.get("text", ""), "entry.content.text", max_length=200000)
    data = validate_section_data(
        role,
        content.get("data", {}),
        partial=False,
        entry_type=entry_type,
    )
    extensions = validate_extensions(content.get("extensions", {}))
    refs = validate_source_refs(content.get("source_refs", []))
    related_refs = validate_related_refs(content.get("related_refs", []))
    return {
        "text": text,
        "data": data,
        "extensions": extensions,
        "source_refs": refs,
        "related_refs": related_refs,
    }


def validate_source_refs(value: Any) -> list[str]:
    return _validate_ref_list(
        value,
        field="source_refs",
        code="entry.source_refs_invalid",
    )


def _validate_ref_list(value: Any, *, field: str, code: str) -> list[str]:
    raw_refs = value
    if not isinstance(raw_refs, list) or any(
        not isinstance(item, str) or not item.strip() or len(item) > 1000
        for item in raw_refs
    ):
        raise PlanListError(
            code,
            f"{field} 必须是最多 100 个长度为 1-1000 的非空字符串",
        )
    refs = list(dict.fromkeys(item.strip() for item in raw_refs))
    if len(refs) > 100:
        raise PlanListError(
            code,
            f"{field} 最多包含 100 项",
        )
    return refs


def validate_related_refs(value: Any) -> list[str]:
    refs = _validate_ref_list(
        value,
        field="related_refs",
        code="entry.related_refs_invalid",
    )
    normalized = []
    for ref in refs:
        if ref.startswith(("SPC:", "STG:", "TOP:", "ENT:")):
            try:
                ref = validate_resource_ref(ref)
            except PlanListError as error:
                raise PlanListError(
                    "entry.related_refs_invalid",
                    f"相关页面引用无效: {ref}",
                    details={"cause": error.code},
                ) from error
        normalized.append(ref)
    return list(dict.fromkeys(normalized))


def validate_space_create(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "key", "name", "stage_name", "stage_key"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "key": validate_resource_key(body.get("key"), code="space.key_invalid"),
        "name": _bounded_text(body.get("name"), "name", required=True, max_length=200),
        "stage_name": _bounded_text(
            body.get("stage_name", "Working"), "stage_name", max_length=200
        )
        or "Working",
        "stage_key": validate_resource_key(
            body.get("stage_key", "working"),
            field="stage_key",
            code="stage.key_invalid",
        ),
    }


def validate_space_fork(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "key", "name", "stage_key", "revision"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    revision = _optional_int(body.get("revision"), "revision", "space.revision_invalid")
    if revision is not None and revision < 0:
        raise PlanListError("space.revision_invalid", "revision 不能小于 0")
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "key": validate_resource_key(body.get("key"), code="space.key_invalid"),
        "name": _bounded_text(body.get("name"), "name", required=True, max_length=200),
        "stage_key": validate_resource_key(
            body.get("stage_key", "working"),
            field="stage_key",
            code="stage.key_invalid",
        ),
        "revision": revision,
    }


def validate_space_archive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
    }


def validate_space_unarchive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
    }


def validate_stage_create(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "key", "name"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "key": validate_resource_key(body.get("key"), code="stage.key_invalid"),
        "name": _bounded_text(body.get("name"), "name", required=True, max_length=200),
    }


def validate_stage_seal(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {
            "request_id",
            "expected_revision",
            "create_next",
            "next_stage_key",
        },
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "create_next": bool(body.get("create_next", True)),
        "next_stage_key": (
            validate_resource_key(
                body["next_stage_key"],
                field="next_stage_key",
                code="stage.key_invalid",
            )
            if body.get("next_stage_key") is not None
            else None
        ),
    }


def validate_topic_create(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "key", "title", "status"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
        immutable_code="topic.field_immutable",
    )
    status = str(body.get("status") or "active").strip()
    if status not in TOPIC_STATUSES:
        raise PlanListError("topic.status_invalid", "不支持的 topic status")
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "topic.revision_conflict",
        ),
        "key": validate_resource_key(body.get("key"), code="topic.key_invalid"),
        "title": _bounded_text(
            body.get("title"), "topic.title", required=True, max_length=300
        ),
        "status": status,
    }


def validate_topic_patch(body: dict[str, Any]) -> dict[str, Any]:
    topic_immutable = {
        "id",
        "public_id",
        "space_id",
        "key",
        "created_revision",
        "created_at",
        "origin_topic_id",
        "archived_at",
        "sort_key",
    }
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "title", "status"},
        immutable=topic_immutable,
        immutable_code="topic.field_immutable",
    )
    result: dict[str, Any] = {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "topic.revision_conflict",
        ),
    }
    if "title" in body:
        result["title"] = _bounded_text(
            body["title"], "topic.title", required=True, max_length=300
        )
    if "status" in body:
        status = str(body["status"] or "").strip()
        if status not in TOPIC_STATUSES:
            raise PlanListError("topic.status_invalid", "不支持的 topic status")
        result["status"] = status
    if not any(key in result for key in ("title", "status")):
        raise PlanListError("topic.patch_empty", "PATCH 至少需要修改一个字段")
    return result


def validate_topic_archive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable={"key", "id", "public_id", "created_revision", "archived_at"},
        immutable_code="topic.field_immutable",
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "topic.revision_conflict",
        ),
    }


def validate_topic_unarchive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable={"key", "id", "public_id", "created_revision", "archived_at"},
        immutable_code="topic.field_immutable",
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "topic.revision_conflict",
        ),
    }


def validate_entry_create(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        ENTRY_CREATE_FIELDS,
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    role = validate_section_role(body.get("section_role"))
    section = SECTION_CODE_BY_ROLE[role]
    entry_type = str(body.get("entry_type") or "note").strip()
    if entry_type not in ENTRY_TYPES:
        raise PlanListError("entry.type_invalid", "不支持的 type")
    if entry_type not in SECTION_BY_ROLE[role].entry_types:
        raise PlanListError(
            "entry.type_not_allowed",
            f"{section} 不允许 type={entry_type}",
        )
    if "content" not in body:
        raise PlanListError(
            "entry.content_required",
            "Entry 必须提供 content envelope",
        )
    status = validate_entry_status(body.get("status"), entry_type)
    parent_id = body.get("parent_id")
    if parent_id is not None:
        parent_id = validate_public_id(parent_id, "entry.parent_invalid")
    if role == "C_STATE" and parent_id is not None:
        raise PlanListError(
            "entry.parent_not_allowed",
            "C 不允许建立父子层级",
        )
    if role in {"G_TOPIC", "P_PROGRESS"} and body.get("sort_key") is not None:
        raise PlanListError(
            "entry.sort_generated",
            f"{section} 的生成编号和排序由后端维护，不接受 sort_key",
        )
    if role in {"G_TOPIC", "P_PROGRESS"}:
        if parent_id is None and entry_type != "task":
            raise PlanListError(
                "entry.plan_root_required",
                f"{section} 根条目必须是 task",
            )
        if entry_type == "test" and parent_id is None:
            raise PlanListError(
                "entry.test_parent_required",
                "test 必须声明所属 task、argument 或 test",
            )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "key": validate_resource_key(body.get("key"), code="entry.key_invalid"),
        "section_role": role,
        "entry_type": entry_type,
        "status": status,
        "title": validate_entry_title(role, body.get("title")),
        "content": validate_entry_content(
            role,
            body.get("content"),
            entry_type,
        ),
        "parent_id": parent_id,
        "sort_key": validate_sort_key(body.get("sort_key")),
    }


def validate_entry_status(value: Any, entry_type: str) -> str:
    status = str(value or "open").strip()
    if entry_type in EXECUTION_ENTRY_TYPES:
        if status not in EXECUTION_STATUSES:
            raise PlanListError(
                "entry.execution_status_invalid",
                (
                    "P/A/T 执行状态必须是 "
                    "open|active|blocked|done"
                ),
            )
        return status
    if status not in ENTRY_STATUSES:
        raise PlanListError("entry.status_invalid", "不支持的 entry status")
    return status


def validate_public_entry_create(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        PUBLIC_ENTRY_CREATE_FIELDS,
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    section = validate_section_code(body.get("section"))
    default_type = "task" if section in {"G", "P"} else "note"
    entry_type = str(body.get("type") or default_type).strip()
    internal = {
        key: value
        for key, value in body.items()
        if key not in {"section", "type"}
    }
    internal["section_role"] = SECTION_ROLE_BY_CODE[section]
    internal["entry_type"] = entry_type
    return validate_entry_create(internal)


def validate_entry_patch(body: dict[str, Any]) -> dict[str, Any]:
    subresource_fields = sorted(
        field for field in ("content", "data", "extensions") if field in body
    )
    if subresource_fields:
        raise PlanListError(
            "entry.field_subresource_required",
            "以下字段必须使用专用 API: "
            + ", ".join(subresource_fields),
        )
    reject_unknown_fields(
        body,
        ENTRY_BASE_MUTABLE_FIELDS,
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    result: dict[str, Any] = {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
    }
    if "status" in body:
        status = str(body["status"] or "").strip()
        if status not in ENTRY_STATUSES:
            raise PlanListError("entry.status_invalid", "不支持的 entry status")
        result["status"] = status
    if "title" in body:
        result["title"] = _bounded_text(
            body["title"],
            "entry.title",
            required=True,
            max_length=300,
        )
    if "text" in body:
        result["text"] = _bounded_text(
            body["text"], "entry.text", max_length=200000
        )
    if "source_refs" in body:
        result["source_refs"] = validate_source_refs(body["source_refs"])
    if "related_refs" in body:
        result["related_refs"] = validate_related_refs(body["related_refs"])
    if not any(
        key in result
        for key in ("status", "title", "text", "source_refs", "related_refs")
    ):
        raise PlanListError("entry.patch_empty", "PATCH 至少需要修改一个字段")
    return result


def validate_entry_data_patch(body: dict[str, Any]) -> dict[str, Any]:
    if "remove" in body:
        raise PlanListError(
            "entry.data_remove_forbidden",
            "核心 data 字段不可删除；请把值重置为空数组或空字符串",
        )
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "set"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    raw_set = parse_json_object(body.get("set"), "entry.data.set")
    if not raw_set:
        raise PlanListError("entry.data_patch_empty", "set 至少需要一个字段")
    all_core_fields = {
        field
        for defaults in SECTION_DATA_DEFAULTS.values()
        for field in defaults
    }
    unknown = sorted(set(raw_set) - all_core_fields)
    if unknown:
        raise PlanListError(
            "entry.data_unknown_field",
            f"核心 data 不支持字段: {', '.join(unknown)}",
        )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "set": raw_set,
    }


def validate_extension_put(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "schema_version", "payload"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    package = validate_extension_package(
        {
            "schema_version": body.get("schema_version"),
            "payload": body.get("payload", {}),
        }
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "schema_version": package["schema_version"],
        "payload": package["payload"],
    }


def validate_extension_patch(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "schema_version", "set", "remove"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    set_fields = validate_extension_fields(
        body.get("set", {}),
        "extension.set",
        required=False,
    )
    raw_remove = body.get("remove", [])
    if not isinstance(raw_remove, list) or any(
        not isinstance(item, str) for item in raw_remove
    ):
        raise PlanListError(
            "extension.remove_invalid",
            "remove 必须是字段名数组",
        )
    remove_fields: list[str] = []
    for item in raw_remove:
        if not _EXTENSION_FIELD_RE.fullmatch(item):
            raise PlanListError(
                "extension.field_invalid",
                f"扩展字段名非法: {item}",
            )
        if item in remove_fields:
            continue
        remove_fields.append(item)
    conflict = sorted(set(set_fields) & set(remove_fields))
    if conflict:
        raise PlanListError(
            "extension.field_conflict",
            f"字段不能同时 set 和 remove: {', '.join(conflict)}",
        )
    version = None
    if "schema_version" in body:
        version = _optional_int(
            body["schema_version"],
            "schema_version",
            "extension.schema_version_invalid",
        )
        if version is None or version < 1:
            raise PlanListError(
                "extension.schema_version_invalid",
                "schema_version 必须是正整数",
            )
    if not set_fields and not remove_fields and version is None:
        raise PlanListError(
            "extension.patch_empty",
            "扩展 PATCH 至少需要 set、remove 或 schema_version",
        )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "schema_version": version,
        "set": set_fields,
        "remove": remove_fields,
    }


def validate_extension_delete(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
    }


def validate_batch_entries(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "entries"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    request_id = validate_request_id(body.get("request_id"))
    raw_entries = body.get("entries")
    if not isinstance(raw_entries, list) or not 1 <= len(raw_entries) <= 200:
        raise PlanListError("entry.batch_invalid", "entries 必须是 1-200 项的数组")
    entries = []
    for raw in raw_entries:
        if not isinstance(raw, dict):
            raise PlanListError("entry.batch_invalid", "batch entry 必须是 object")
        values = validate_entry_create({**raw, "request_id": request_id})
        values.pop("request_id", None)
        entries.append(values)
    return {
        "request_id": request_id,
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "entries": entries,
    }


def validate_public_batch_entries(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "entries"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    request_id = validate_request_id(body.get("request_id"))
    raw_entries = body.get("entries")
    if not isinstance(raw_entries, list) or not 1 <= len(raw_entries) <= 200:
        raise PlanListError("entry.batch_invalid", "entries 必须是 1-200 项的数组")
    entries = []
    for raw in raw_entries:
        if not isinstance(raw, dict):
            raise PlanListError("entry.batch_invalid", "batch entry 必须是 object")
        reject_unknown_fields(
            raw,
            PUBLIC_ENTRY_CREATE_FIELDS - {"request_id", "expected_revision"},
            immutable=IMMUTABLE_ENTRY_FIELDS,
        )
        values = validate_public_entry_create(
            {**raw, "request_id": request_id}
        )
        values.pop("request_id", None)
        entries.append(values)
    return {
        "request_id": request_id,
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "entries": entries,
    }


def validate_relation(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {
            "request_id",
            "expected_revision",
            "to_entry_id",
            "to_ref",
            "relation_type",
        },
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    relation_type = str(body.get("relation_type") or "").strip()
    if relation_type not in RELATION_TYPES:
        raise PlanListError("relation.type_invalid", "不支持的 relation_type")
    to_entry_id = body.get("to_entry_id")
    to_ref = body.get("to_ref")
    if bool(to_entry_id) == bool(to_ref):
        raise PlanListError(
            "relation.target_invalid",
            "to_entry_id 和 to_ref 必须且只能提供一个",
        )
    if to_entry_id:
        to_entry_id = validate_public_id(to_entry_id, "entry.not_found")
    if to_ref:
        parsed = parse_resource_ref(to_ref)
        if parsed["kind"] != "ENT":
            raise PlanListError(
                "relation.target_invalid",
                "to_ref 必须是 ENT: ref",
            )
        to_ref = parsed["ref"]
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "to_entry_id": to_entry_id,
        "to_ref": to_ref,
        "relation_type": relation_type,
    }


def validate_relation_remove(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
    }


def validate_entry_move(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "parent_id", "sort_key"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    parent_id = body.get("parent_id")
    if parent_id is not None:
        parent_id = validate_public_id(parent_id, "entry.parent_invalid")
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "parent_id": parent_id,
        "sort_key": validate_sort_key(body.get("sort_key")),
    }


def validate_public_entry_move(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "parent_id"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return validate_entry_move(body)


def validate_entry_reorder(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "before_id", "after_id"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    before = body.get("before_id")
    after = body.get("after_id")
    if before is not None:
        before = validate_public_id(before, "entry.not_found")
    if after is not None:
        after = validate_public_id(after, "entry.not_found")
    if before and after:
        raise PlanListError("entry.reorder_invalid", "before_id 和 after_id 只能给一个")
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "before_id": before,
        "after_id": after,
    }


def validate_entry_archive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "recursive"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "recursive": bool(body.get("recursive", True)),
    }


def validate_entry_unarchive(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "recursive"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "recursive": bool(body.get("recursive", False)),
    }


def validate_entry_delete(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "recursive"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "recursive": bool(body.get("recursive", True)),
    }


def validate_current_focus(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "expected_revision", "entry_id"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    if "entry_id" not in body:
        raise PlanListError(
            "focus.entry_id_required",
            "切换当前焦点时必须显式提供 entry_id；清空时使用 null",
        )
    entry_id = body.get("entry_id")
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "entry.revision_conflict",
        ),
        "entry_id": (
            validate_public_id(entry_id, "entry.not_found")
            if entry_id is not None
            else None
        ),
    }


def validate_workspace_backup(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {"request_id": validate_request_id(body.get("request_id"))}


def validate_workspace_restore(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "source", "confirmed"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    if body.get("confirmed") is not True:
        raise PlanListError(
            "restore.confirmation_required",
            "恢复会覆盖当前账本；必须取得用户明确确认",
            status=409,
        )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "source": _bounded_text(
            body.get("source"),
            "restore.source",
            required=True,
            max_length=4096,
        ),
        "confirmed": True,
    }


def validate_focus(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {"request_id", "space_id", "stage_id"},
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "space_id": (
            validate_public_id(body.get("space_id"), "space.not_found")
            if body.get("space_id")
            else None
        ),
        "stage_id": (
            validate_public_id(body.get("stage_id"), "stage.not_found")
            if body.get("stage_id")
            else None
        ),
    }


def validate_extract(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {
            "request_id",
            "expected_revision",
            "scope",
            "stage_id",
            "format",
            "filters",
        },
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    scope = str(body.get("scope") or "space").strip()
    if scope not in {"space", "stage", "subtree", "query"}:
        raise PlanListError("extract.scope_invalid", "无效的提取 scope")
    format = str(body.get("format") or "jsonl").strip()
    if format not in {"json", "jsonl"}:
        raise PlanListError("extract.format_invalid", "format 必须是 json/jsonl")
    raw_filters = body.get("filters") or {}
    if not isinstance(raw_filters, dict):
        raise PlanListError("extract.filters_invalid", "filters 必须是 JSON object")
    allowed_filter_keys = {
        "include_archived",
        "section_roles",
        "entry_types",
        "statuses",
        "updated_since_revision",
        "topic_id",
        "root_entry_id",
    }
    unknown = sorted(set(raw_filters) - allowed_filter_keys)
    if unknown:
        raise PlanListError(
            "extract.filters_invalid",
            f"未知 filters: {', '.join(unknown)}",
        )
    filters: dict[str, Any] = {}
    if bool(raw_filters.get("include_archived", False)):
        filters["include_archived"] = True
    raw_roles = raw_filters.get("section_roles")
    if raw_roles is not None:
        if not isinstance(raw_roles, list):
            raise PlanListError("extract.filters_invalid", "section_roles 必须是数组")
        filters["section_roles"] = sorted(
            {validate_section_role(value) for value in raw_roles}
        )
    for field, allowed in (
        ("entry_types", ENTRY_TYPES),
        ("statuses", ENTRY_STATUSES),
    ):
        values = raw_filters.get(field)
        if values is None:
            continue
        if not isinstance(values, list) or any(
            not isinstance(value, str) or value not in allowed for value in values
        ):
            raise PlanListError("extract.filters_invalid", f"{field} 含无效值")
        filters[field] = sorted(set(values))
    if raw_filters.get("updated_since_revision") is not None:
        filters["updated_since_revision"] = _optional_int(
            raw_filters["updated_since_revision"],
            "updated_since_revision",
            "extract.filters_invalid",
        )
    if raw_filters.get("topic_id"):
        filters["topic_id"] = validate_public_id(
            raw_filters["topic_id"], "topic.not_found"
        )
    if raw_filters.get("root_entry_id"):
        filters["root_entry_id"] = validate_public_id(
            raw_filters["root_entry_id"], "entry.not_found"
        )
    return {
        "request_id": validate_request_id(body.get("request_id")),
        "expected_revision": _optional_int(
            body.get("expected_revision"),
            "expected_revision",
            "extract.revision_conflict",
        ),
        "scope": scope,
        "stage_id": (
            validate_public_id(body.get("stage_id"), "stage.not_found")
            if body.get("stage_id")
            else None
        ),
        "format": format,
        "filters": filters,
        "public_filters": public_filters_from_internal(filters),
    }


def public_filters_from_internal(filters: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if filters.get("include_archived"):
        result["include_archived"] = True
    if "section_roles" in filters:
        result["sections"] = [
            SECTION_CODE_BY_ROLE[role] for role in filters["section_roles"]
        ]
    if "entry_types" in filters:
        result["types"] = list(filters["entry_types"])
    for key in (
        "statuses",
        "updated_since_revision",
        "topic_id",
        "root_entry_id",
    ):
        if key in filters:
            result[key] = filters[key]
    return result


def validate_public_extract(body: dict[str, Any]) -> dict[str, Any]:
    reject_unknown_fields(
        body,
        {
            "request_id",
            "expected_revision",
            "scope",
            "stage_id",
            "format",
            "filters",
        },
        immutable=IMMUTABLE_ENTRY_FIELDS,
    )
    raw_filters = parse_json_object(body.get("filters", {}), "extract.filters")
    allowed = {
        "include_archived",
        "sections",
        "types",
        "statuses",
        "updated_since_revision",
        "topic_id",
        "root_entry_id",
    }
    unknown = sorted(set(raw_filters) - allowed)
    if unknown:
        raise PlanListError(
            "extract.filters_invalid",
            f"未知 filters: {', '.join(unknown)}",
        )
    filters = {
        key: value
        for key, value in raw_filters.items()
        if key not in {"sections", "types"}
    }
    if "sections" in raw_filters:
        sections = raw_filters["sections"]
        if not isinstance(sections, list):
            raise PlanListError("extract.filters_invalid", "sections 必须是数组")
        filters["section_roles"] = [
            SECTION_ROLE_BY_CODE[validate_section_code(value)]
            for value in sections
        ]
    if "types" in raw_filters:
        filters["entry_types"] = raw_filters["types"]
    public_body = {
        **{
            key: value
            for key, value in body.items()
            if key != "filters"
        },
        "filters": filters,
    }
    return validate_extract(public_body)


def validate_sort_key(value: Any, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise PlanListError("sort_key.required", "sort_key 不能为空")
        return None
    text = str(value).strip()
    if not _SORT_KEY_RE.fullmatch(text):
        raise PlanListError(
            "sort_key.invalid",
            "sort_key 必须为 1-64 位字母、数字或 . _ : -",
        )
    return text
