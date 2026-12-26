# PlanList 审计包导出与阶段封口

标准脚本：

```text
scripts/export_audit_bundle.py
```

脚本只使用 HTTP API，不读取 SQLite、WAL 或备份文件。默认模式是正式的“阶段封口导出”：
导出成功即完成阶段切换；`--topic-ref` 与 `--space-ref` 是阶段中途的只读预览。

## 1. 正式阶段封口导出

```powershell
python scripts/export_audit_bundle.py `
  --workspace 'D:\Projects\Demo' `
  --api-url 'http://127.0.0.1:8766/api/v1' `
  --output 'D:\Projects\Demo\output\planlist-audit'
```

默认不传 `--topic-ref` / `--space-ref`：

1. 校验 workspace、health、结构和 schema 3。
2. 在未归档 Space 中寻找活动 Stage。若整个 workspace 恰好有一个活动 Stage，自动选择；
   若有多个，返回 `stage.selection_required` 并列出候选，不执行封口；此时必须由用户选择并
   传入 `--stage-ref STG:<space>.<stage>`。
3. 锁定当前 Space revision，然后调用 `POST /stages/{id}/seal`，发送
   `create_next: true` 和确定性 `request_id`。
4. 服务端在同一事务中：
   - 把当前 Stage 标为 `sealed`；
   - 把当前 Space 所有仍活跃的 Topic 写入 `archived_at`；
   - 生成仅包含本次被封存 Topic 的不可变快照，保留这些 Topic 内此前已归档的 Entry；
   - 绑定 `sealed_snapshot_id`，记录 Stage/Topic seal 事件；
   - 创建下一 Stage，并把指向旧 Stage 的 workspace focus 切到下一 Stage。
5. 脚本重新读取 workspace、health 与结构检查，使用服务器上的不可变封口快照生成审计包。

成功后是一个新的开始：当前 Stage 没有活跃主题。旧主题在 HTML“已封存主题”中只读且默认
折叠；后续工作新建 Topic，或由用户明确要求后显式 `unarchive`。恢复旧 Topic 不会自动恢复
其归档 Entry 或旧焦点。

需要无后继 Stage 的纯 API 封口时，显式传 `create_next: false`；标准审计脚本始终创建下一
Stage。`--stage-ref` 已指向封存 Stage 时，脚本不会再次封口或新建 Stage，而是从
`sealed_snapshot_id` 重建同一个不可变快照的审计包。

## 2. 只读预览模式

阶段中途只想导出当前内容、不触发封口时，必须显式选择：

```powershell
# 单个 Topic 预览
python scripts/export_audit_bundle.py `
  --workspace 'D:\Projects\Demo' `
  --topic-ref 'TOP:main.current-design' `
  --api-url 'http://127.0.0.1:8766/api/v1' `
  --output 'D:\Projects\Demo\output\planlist-audit'

# 整个 Space 预览
python scripts/export_audit_bundle.py `
  --workspace 'D:\Projects\Demo' `
  --space-ref 'SPC:main' `
  --api-url 'http://127.0.0.1:8766/api/v1' `
  --output 'D:\Projects\Demo\output\planlist-audit'
```

- Topic 预览在 API 层使用 `scope=subtree` + `filters.topic_id`，包含该 Topic 的完整 C/G/P、
  全部 Entry（含归档）、关系、扩展和 C 焦点。
- Space 预览使用 `scope=space`，包含该 Space 下全部 Topic。
- 两种预览均固定 `format=jsonl`、`include_archived=true`，manifest 中
  `policy.final=false`、`policy.lifecycle_effect="none"`。
- 预览不封存 Stage 或 Topic；它不是正式阶段封口包，不能当作阶段切换凭据。
- `--stage-ref`、`--topic-ref`、`--space-ref` 三选一。`--stage-ref` 是唯一正式模式。

## 3. 参数

| 参数 | 必需 | 含义 |
| --- | --- | --- |
| `--workspace` | 是 | 当前工程绝对路径；必须与 `/workspace.workspace_path` 一致 |
| `--stage-ref` | 正式模式可选 | `STG:<space>.<stage>`；活动 Stage 封口，已封存 Stage 重建审计包 |
| `--topic-ref` | 预览可选 | `TOP:<space>.<topic>`；只读预览单个 Topic |
| `--space-ref` | 预览可选 | `SPC:<space>`；只读预览整个 Space |
| `--api-url` | 否 | 默认 `PLANLIST_API_URL`，否则 `http://127.0.0.1:8766/api/v1` |
| `--output` | 否 | 审计包父目录；默认 `<workspace>/output/planlist-audit` |
| `--expected-revision` | 否 | 活动 Stage 封口前核对 Space revision；已封存 Stage 核对 `sealed_revision` |

脚本不会自动启动 runtime。API 不在线时先按主 skill 的启动流程处理。

## 4. 固定策略与 manifest

正式 Stage 模式：

```json
{
  "scope": "stage",
  "stage_ref": "STG:main.working",
  "format": "jsonl",
  "include_archived": true,
  "final": true,
  "lifecycle_effect": "seal_stage_and_topics"
}
```

Topic 预览的 `policy.scope="topic"`，Space 预览的 `policy.scope="space"`，二者均为
`final=false`、`lifecycle_effect="none"`。

`manifest.json` 使用 `audit_schema_version: 2`，并包含：

- `bundle_id`：正式包为 `PSC:<space>.<stage>:r<revision>:<extraction-id>`；预览包为
  `PLA:...`。
- `workspace`、`space`、`revision`、PlanList application/schema 版本、health 和 structure check。
- 正式包的顶层 `stage`：`status=sealed`、`sealed_revision`、`sealed_at`、
  `sealed_snapshot_id`。
- `policy`：如上。
- `context.stages` 与 `context.workspace_focus`：正式封口后重新读取，focus 指向新 Stage。
- `extraction`：ID、是否复用既有快照、content/file/ZIP 哈希和计数。
- `coverage`、`review` 与 `files`：逐项覆盖、核查表和文件完整性。
- 正式包独有的 `closure`：

```json
{
  "final": true,
  "stage_sealed": true,
  "topics_sealed": true,
  "sealed_revision": 32,
  "sealed_at": "2026-12-15T18:00:00+08:00",
  "sealed_topic_refs": ["TOP:main.design-a", "TOP:main.design-b"],
  "next_stage_ref": "STG:main.stage-2",
  "stage_sealed_now": true
}
```

`stage_sealed_now=false` 表示复用先前已封存 Stage 的不可变快照并重建审计包。
服务器快照和提取记录不会被改写；新输出目录是新的本地审计包，因此其 `manifest.json`
仍会因 `generated_at`、`extraction.reused`（`false → true`）和
`closure.stage_sealed_now`（`true → false`）不同而具有不同自哈希。判断是否复用同一快照时，
应比较 `extraction_id`、`content_sha256`、`file_sha256`、`source_zip_sha256`，以及
`resource-index.jsonl`、`audit-items.jsonl`、`source-extraction.zip` 的哈希；不要要求两次
`manifest.json` 字节相同。

### 版本兼容判断

不同版本坐标含义不同，下游应按字段分别判断：

- PlanList 接口兼容：在线 `GET /workspace` 的 `data.schema_version`，或审计包内
  `manifest.workspace.schema_version`（当前 `3`）。
- 审计包格式兼容：`manifest.audit_schema_version`（当前 `2`）。
- 核查表格式兼容：`review-sheet.jsonl` 逐行 `checklist_schema_version`（当前 `1`）；
  包级镜像为 `manifest.review.schema_version`（当前同样为 `1`）。
- `manifest.workspace.application_version`、`manifest.generator.version`、
  `manifest.generator.skill_version` 是来源与诊断信息，不单独作为拒绝或接受整包的唯一门槛。
- 纯文档修改默认保持 Skill 版本 `3.8.3`；若维护惯例要求提升 Skill 版本，必须同步修改
  `skills/plan-list/scripts/export_audit_bundle.py` 的 `SKILL_VERSION`，避免 manifest 的
  `generator.skill_version` 与 Skill 头版本不一致。

## 5. 输出目录

```text
planlist-stage-audit-<space>-<stage>-r<revision>-<extraction-id>/   # 正式阶段包
planlist-audit-<space>-<topic>-r<revision>-<extraction-id>/         # Topic 预览
planlist-audit-<space>-r<revision>-<extraction-id>/                 # Space 预览
|-- manifest.json
|-- resource-index.jsonl
|-- audit-items.jsonl
|-- review-sheet.jsonl
`-- source-extraction.zip
```

### `resource-index.jsonl`

完整资源台账，每行包含 `resource_kind`、稳定 `resource_id`、`ref`、父 ref、状态、归档标记、
`source_sha256` 和来源对象。资源种类为：

```text
workspace
space
stage
topic
section
entry
relation
```

正式 Stage 包只把选中的封存 Stage 作为 `stage` 资源；其他 Stage 只出现在 `context.stages`，
不混入本阶段快照。

### `audit-items.jsonl`

面向逐项核查的内容表，每个 Topic 和 Entry 一行。Entry 行包含稳定 ref、Section、type、
显示 code、标题、执行状态、归档时间、父/祖先/子 ref、当前焦点、完整 `content`（正文、
核心 data、extensions、source_refs、related_refs）、入向/出向关系和逐项 `source_sha256`。
`code` 只用于显示，长期身份必须使用稳定 ref/resource ID。

### `review-sheet.jsonl`

供下游实例填写的可变核查表，由 `topic`、`entry`、`claim` 三类行组成：

- 每个 Topic 恰好一行 `topic`。
- 每个 Entry 恰好一行 `entry`。
- task 的 `completed/active/next/blockers`、argument 的
  `arguments/decisions/constraints`、test 的 `expected/actual/evidence`、note 的
  `facts/scope/blockers` 和非空 extensions 分别生成 `claim` 行。

PlanList 预填身份、计划声明、路径、source refs、revision、source hash 和核查提示。下游只
填写结果字段：

```text
review_status: pending | in_progress | done | blocked
decision:      pending | no_change | update | defer | conflict
verdict:       null | implemented | partial | missing | conflict | not_applicable
write_status:  null | written | verified | failed
```

`evidence[]` 保存可复现证据；`targets[]` 保存下游自己的长期资源目标。下游不得改写
`check_id`、`audit_id`、`resource_ref`、`claim_path`、计划正文或 `source_sha256`。

### `source-extraction.zip`

PlanList API 生成的原始提取 ZIP，包含：

```text
topics.jsonl
sections.jsonl
entries.jsonl
relations.jsonl
manifest.json
```

阶段快照中的 Topic 全部带封存时间，且只包含封口前仍活跃的 Topic；已经手工归档的旧 Topic
以及更早 Stage 的 Topic 不会混入。

## 6. 完整性门禁

脚本发布目录前验证：

1. workspace 身份、schema 3、SQLite integrity 与结构检查。
2. 锁定 revision、提取 scope、`include_archived=true` 和 manifest content/file/ZIP 哈希。
3. Topic × 3 固定 Section、Entry 所属 Topic/Section/父链、Relation 两端 Entry。
4. 每个 Topic/Entry 恰好进入一次 audit table；audit ID 与 claim path 唯一。
5. review sheet 覆盖全部 audit item，且身份与计划内容可重新推导一致。
6. 正式 Stage 包额外验证：`policy.final=true`、Stage 已封存、快照 revision 等于
   `sealed_revision`、快照内所有 Topic 已封存、`closure.sealed_topic_refs` 等于快照 Topic
   集合。

任一门禁失败即返回稳定错误码并删除临时包，不发布半成品。

## 7. 离线复核与核查完成门禁

导出脚本内部已执行门禁，但下游仍应使用独立验证器重算：

```powershell
python scripts/verify_audit_bundle.py `
  --bundle 'D:\Projects\Demo\output\planlist-audit\planlist-stage-audit-...' `
  --workspace 'D:\Projects\Demo' `
  --output 'D:\Projects\Demo\output\audit-verification.json'
```

验证器不连接 API，重算文件集合、不可变文件哈希、source ZIP、JSONL 行数、资源覆盖、逐项
source hash、selection policy、Stage closure 与 review sheet 对齐。`review-sheet.jsonl` 的
处理字段可变，但身份字段和 source hash 不可变。

所有核查完成后：

```powershell
python scripts/verify_audit_bundle.py `
  --bundle 'D:\Projects\Demo\output\planlist-audit\planlist-stage-audit-...' `
  --workspace 'D:\Projects\Demo' `
  --require-review-complete
```

该模式要求每行 `review_status=done`、包含 verdict 和 `planlist_update_required`；
`requires_source_check=true` 的行还必须有 evidence 或明确 notes。任一行未完成返回
`audit_verify.review_incomplete`。

成功条件为退出码 `0` 且 `ok == true`、`checks_passed == checks_total`。报告还包含 bundle ID、
revision、extraction ID、Stage ref、manifest/source ZIP/content/file 哈希及逐项 checks。

## 8. 幂等、重试与已有目录

- 活动 Stage 正式导出使用确定性 seal `request_id`；同 Stage 重试返回原封口回执或复用其
  `sealed_snapshot_id`，不会重复创建下一 Stage。
- 服务器封口成功但本地下载、打包或进程失败时，Stage 已封口。先重读 Stage；用同一
  `--stage-ref` 和原输出目录重跑，从既有快照补出审计包并校验，不再次封口。
- 已存在且不可变文件哈希一致时返回 `already_exists`，不覆盖用户已填写的 review sheet。
- 已存在但文件、身份、policy、closure 或 coverage 不一致时返回 `existing_bundle_invalid`，
  不覆盖原件；隔离问题目录后从未改写的快照重建到新目录。
- 结构检查失败、revision 冲突或快照写入失败时，服务器封口事务整体回滚，不留下半封口状态。

## 9. 下游边界

正式 Stage 包表达封口瞬间本阶段生效过的短期记忆，不表达：

- 实现阶段前早已手工归档且未在本阶段恢复的 Topic。
- 其他 Space 或其他 Stage 的完整内容（只在必要上下文中列 Stage/focus 元数据）。
- 完整变更历史、请求回执或硬删除历史。
- 下游长期资源的最终格式。

PlanList 只负责结构化短期记忆、阶段封口、完整快照和逐项核查表。下游按
`resource_ref`/`entry_ref` 自主映射长期资源，并在 review sheet 记录逐项结果。

故障演练与恢复门禁见 [failure-recovery.md](failure-recovery.md)。
