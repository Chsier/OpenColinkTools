# PlanList 审计包导出

标准脚本：

```text
scripts/export_audit_bundle.py
```

它面向 Plan Book、FSM 或其他下游消费者，生成不可变的 PlanList 当前状态审计包。脚本只使用
HTTP API，不读取 SQLite、WAL 或备份文件。

## 使用

```powershell
python scripts/export_audit_bundle.py `
  --workspace 'D:\Work\Project' `
  --topic-ref 'TOP:main.current-design' `
  --api-url 'http://127.0.0.1:8766/api/v1' `
  --output 'D:\Work\Project\output\planlist-audit'
```

参数：

| 参数 | 必需 | 含义 |
| --- | --- | --- |
| `--workspace` | 是 | 当前工程绝对路径；必须与 `/workspace.workspace_path` 一致 |
| `--topic-ref` | 默认选择 | 只导出单个 Topic，格式 `TOP:<space>.<topic>` |
| `--space-ref` | 显式可选 | 导出该 Space 的全部 Topic，格式 `SPC:<key>` |
| `--api-url` | 否 | 默认 `PLANLIST_API_URL`，否则 `http://127.0.0.1:8766/api/v1` |
| `--output` | 否 | 审计包父目录；默认 `<workspace>/output/planlist-audit` |
| `--expected-revision` | 否 | 与当前 revision 不等时停止；省略时自动锁定当前 revision |

Topic 是默认模式：

- 提供 `--topic-ref` 时精确导出该 Topic。
- 两者都省略时，只在整个 workspace 恰好有 1 个活动 Topic 的情况下自动选择。
- 有多个活动 Topic 时返回 `topic.selection_required` 并列出候选，不猜测目标。
- `--topic-ref` 与 `--space-ref` 不能同时提供。
- 需要该 Space 下所有 Topic 时才显式使用 `--space-ref`。

脚本不会自动启动 runtime。API 不在线时先按主 skill 的启动流程处理。

## 固定策略

Topic 模式：

```json
{
  "audit_scope": "topic",
  "extraction_scope": "subtree",
  "filters": {
    "topic_id": "topic_...",
    "include_archived": true
  }
}
```

Space 模式使用 `audit_scope=space`、`extraction_scope=space`。两种模式都固定
`format=jsonl`、`include_archived=true`，并包含所选范围内的全部 C/G/P Section、Entry、
关系、扩展字段、状态、归档标记和 C 焦点。不会调用可能被 `limit` 截断的
`search` 或 `index`。

## 输出目录

```text
planlist-audit-<space-key>-<topic-key>-r<revision>-<extraction-id>/  # 默认 Topic
planlist-audit-<space-key>-r<revision>-<extraction-id>/            # 显式 Space
|-- manifest.json
|-- resource-index.jsonl
|-- audit-items.jsonl
|-- review-sheet.jsonl
`-- source-extraction.zip
```

### `manifest.json`

顶层身份与完整性文件，包含：

- `bundle_id`
- workspace、Space、所选 Topic、revision
- PlanList application/schema 版本
- `health` 与 `structure_check`
- Stage 清单和 workspace focus
- source extraction ID、content/file/ZIP 哈希
- 资源与审计项计数
- coverage checks
- 包内文件大小、哈希及是否可变

`policy.scope` 为 `topic` 或 `space`。Topic 模式额外包含 `policy.topic_ref` 和顶层
`topic` 资源；Space 模式不包含顶层 `topic`。

### `resource-index.jsonl`

完整资源台账，每行一种资源：

```text
workspace
space
stage
topic
section
entry
relation
```

每行包含稳定 `resource_id`、类型、父 ref、状态、归档状态、来源记录和 `source_sha256`。
该文件用于证明没有资源被遗漏。

### `audit-items.jsonl`

面向逐项核查的内容表，每个 Topic 和 Entry 一行。Topic 行包含标题、状态、归档和
Entry 清单；Entry 行包含：

- `topic_ref`、`entry_ref`、`entry_id`
- Section、type、显示 `code`
- 标题、执行状态、归档时间
- 父 ref、祖先 ref、子 ref
- 是否当前焦点
- 完整 `content`：正文、核心 data、extensions、source_refs、related_refs
- 入向/出向关系
- created/updated revision 与逐项 `source_sha256`

`code` 只用于显示。稳定身份必须使用 `topic_ref`、`entry_ref` 或资源 ID。

### `review-sheet.jsonl`

面向 `stm-fb` 和同类下游 Agent 的可变核查表。它不是 Topic/Entry 的简单副本，而是由
`topic`、`entry`、`claim` 三类行组成：

- 每个 Topic 恰好一行 `topic` 上下文行。
- 每个 Entry 恰好一行 `entry` 汇总行。
- task 的 `completed/active/next/blockers`、argument 的
  `arguments/decisions/constraints`、test 的 `expected/actual/evidence`、note 的
  `facts/scope/blockers` 以及非空 extensions 会分别生成 `claim` 行。

claim 行示例：

```json
{
  "check_id": "CHECK:claim:ENT:main.topic.P.item:content.data.completed[0]",
  "audit_id": "entry:ENT:main.topic.P.item",
  "row_kind": "claim",
  "resource_ref": "ENT:main.topic.P.item",
  "entry_ref": "ENT:main.topic.P.item",
  "section": "P",
  "entry_type": "task",
  "plan_status": "done",
  "claim_kind": "task-completed",
  "claim_path": "content.data.completed[0]",
  "claim_text": "实现 X",
  "claim_value": "实现 X",
  "source_refs": ["src/x.py"],
  "requires_source_check": true,
  "check_instruction": "核实该已完成声明，并记录可复现证据。",
  "review_status": "pending",
  "decision": "pending",
  "verdict": null,
  "evidence": [],
  "targets": [],
  "planlist_update_required": null,
  "write_status": null,
  "notes": "",
  "reviewed_at": null,
  "reviewed_by": null
}
```

PlanList 负责预填身份、计划声明、路径、source refs、revision、source hash 和核查提示。
下游只填写结果字段：

```text
review_status: pending | in_progress | done | blocked
decision:      pending | no_change | update | defer | conflict
verdict:       null | implemented | partial | missing | conflict | not_applicable
write_status:  null | written | verified | failed
```

`evidence[]` 保存源码位置、命令、结果摘要和哈希；`targets[]` 使用通用对象保存后续
Plan Book/FSM 目标与操作。PlanList 不规定这些长期资源的具体内部格式。

下游不得改写 `audit-items.jsonl`，也不得改写 review 行的 `check_id`、`audit_id`、
`resource_ref`、`claim_path`、计划正文或 `source_sha256`。处理结果只写 review 结果字段。

### 核查完成门禁

导出时 manifest 的 `review` 块记录：

- checklist schema 版本；
- Topic/Entry/Claim 行数；
- 必需源码核查数；
- 每个 audit 项是否被覆盖；
- claim path 是否唯一。

所有核查完成后运行：

```powershell
python scripts/verify_audit_bundle.py `
  --bundle 'D:\Work\Project\output\planlist-audit\planlist-audit-...' `
  --workspace 'D:\Work\Project' `
  --require-review-complete
```

该模式要求每行 `review_status=done`、包含 verdict 和 `planlist_update_required`；
`requires_source_check=true` 的行还必须记录 evidence 或明确 notes。任一行未完成即返回
`audit_verify.review_incomplete`。

### `source-extraction.zip`

PlanList API 生成的原始提取 ZIP，用于追溯。ZIP 包含：

```text
topics.jsonl
sections.jsonl
entries.jsonl
relations.jsonl
manifest.json
```

## 完整性门禁

脚本在发布目录前验证：

1. workspace 身份和 schema 3。
2. SQLite integrity 为 `ok`，结构检查通过。
3. extraction revision、workspace ID、scope 和 `include_archived`。
4. manifest content hash、四个 JSONL 聚合 file hash、ZIP 成员。
5. Topic × 3 个固定 Section。
6. Entry 的 Topic、Section、父 Entry 链。
7. Relation 两端 Entry。
8. 每个 Entry 和 Topic 恰好进入一次 audit table。
9. audit ID 唯一，review sheet 覆盖每个 audit item。
10. Topic/Entry 行数量准确，claim path 唯一。
11. review 的身份和计划内容字段与重新推导结果完全一致。

任一检查失败即返回稳定错误码并删除临时包，不发布半成品。

## 离线复核

导出脚本内部已经执行发布门禁，但下游实例不应只信任包内 `coverage.ok`。交付后用独立验证器
重算：

```powershell
python scripts/verify_audit_bundle.py `
  --bundle 'D:\Work\Project\output\planlist-audit\planlist-audit-main-r19-ext_...' `
  --workspace 'D:\Work\Project' `
  --output 'D:\Work\Project\output\audit-verification.json'
```

`--workspace` 可选；提供时会核对包内 workspace 绝对路径。验证器不连接 API，检查文件集合与
不可变文件哈希、source ZIP 成员和重算哈希、JSONL 行数与资源覆盖、逐项 source 哈希，以及
review sheet 与 audit items 的身份对齐。它不因 `review-sheet.jsonl` 的处理字段变化而失败，
但会拒绝被改写或重排的 `audit_id`、`resource_ref`、`source_sha256`。

成功时退出码为 `0`，机器判断条件为：

```text
ok == true and checks_passed == checks_total
```

响应还包含 `bundle_id`、`revision`、`extraction_id`、`manifest_sha256`、
`source_zip_sha256`、`content_sha256`、`file_sha256` 和逐项 `checks`。失败时退出码非零，
返回稳定的 `error.code`、`error.message` 和 `error.details`。

## 幂等与已有目录

- 同一 Space/revision 使用确定性 extraction `request_id`。
- 目录名包含 extraction ID。
- 已存在且 immutable 文件哈希一致时返回 `already_exists`。
- 已存在但哈希、身份或 coverage 不一致时返回 `existing_bundle_invalid`，不覆盖。
- `review-sheet.jsonl` 标记为 mutable，可被下游填写；不作为 immutable 文件验 hash。

## 下游边界

审计包只表达 PlanList revision 当时的短期记忆。它不代表：

- Topic 模式下同一 Space 中的其他 Topic。
- 整个 workspace 中其他 Space。
- 完整变更历史、请求回执或硬删除历史。
- Plan Book、FSM 或其他资源的最终格式。

下游实例必须按 `resource_ref`/`entry_ref` 或自己的资源映射逻辑决定更新目标，并在
`review-sheet.jsonl` 中逐项记录处理结果。
