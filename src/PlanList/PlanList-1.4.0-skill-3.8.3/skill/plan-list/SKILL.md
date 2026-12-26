---
name: plan-list
description: 通过当前工程内的 PlanList HTTP API 维护 .planlist 结构化短期记忆；用于 C/G/P Topic、递归计划、argument/test、当前焦点、状态、关系、归档/恢复、硬删除、检查、备份、阶段封口、提取与可验证审计包导出。只处理当前会话工程，不用于下游长期资源的编辑或写入。
metadata:
  version: "3.8.3"
---

# PlanList

PlanList 是当前工程的短期记忆。人类阅读只读 HTML 并决定计划，Agent 通过 HTTP API
维护条目。不要把计划退回为自由 Markdown，也不要直接访问 SQLite 或 `.planlist` 文件。

## 强制边界

- 只操作调用方当前工程的 `.planlist`，不扫描、不猜测、不复用其他工程的 `.planlist`。
- API 在线时可直接使用，但必须通过 `GET /workspace` 的 `workspace_path` 确认是当前工程。
- API 不在线时，只允许检查 `PLANLIST_HOME`、已安装命令或用户明确给出的 runtime。
- runtime 或工程身份有疑点时停止；找不到 runtime 时要求用户安装或配置，不自行找替代目录。
- 所有数据操作走 HTTP API。CLI 只用于启动服务，禁止直接读写数据库、WAL、备份或导出文件。
- 只接受 schema 3 和当前公开 API；版本或端点不匹配时停止。
- Agent 不能创造新的固定顶层字段；扩展只能写 `agent.*` extension。
- 未经用户明确要求，不执行 archive、unarchive、硬删除、fork、stage seal、extract、
  backup 或 restore。用户明确要求“导出正式阶段审计包”时，按标准脚本执行一次阶段封口及
  随后的只读打包，不额外猜测或扩大范围。
- 不自动压缩、自动备份、自动删除归档或自动写入下游长期资源。
- runtime 启动可能更新应用自己的近期工程列表，并在外层 Git 中最小追加当前 `.planlist`
  到 `.git/info/exclude`。不得把近期列表当作工程发现依据，也不要手工编辑这两个应用管理
  状态。受控测试或用户明确禁止这类持久副作用时，只为本次进程设置
  `PLANLIST_RUNTIME_ROOT=<当前工程内临时目录>` 和
  `PLANLIST_SKIP_OUTER_EXCLUDE=1`，并报告隔离状态；普通使用保持默认。

## 开始

按任务读取：

- C/G/P、Entry 类型、焦点、ref、字段与父子规则：
  [references/data-model.md](references/data-model.md)
- 端点、payload、响应与错误：
  [references/api.md](references/api.md)
- 高频协作、改线、删除、提取和备份：
  [references/workflow.md](references/workflow.md)
- 标准审计包导出、逐项核查表和完整性验证：
  [references/audit-export.md](references/audit-export.md)
- 故障演练、恢复门禁、Windows 中文请求和脚本退出码：
  [references/failure-recovery.md](references/failure-recovery.md)

先确定当前工程绝对路径，并运行：

```text
python scripts/runtime_probe.py --workspace <current-workspace>
```

只有用户或当前工程已经明确提供 runtime 路径时才追加：

```text
python scripts/runtime_probe.py --workspace <current-workspace> \
  --runtime <explicit-runtime-path>
```

处理结果：

- `api_ready`：使用返回的 API URL。
- `launch_required`：只使用返回的 launcher/runtime 启动；启动后重新探测。需要无人值守的
  API 会话时，不要使用依赖浏览器心跳的 launcher。若 probe 返回 `serve`，按其
  `python`、`pythonpath`、`port` 和 `argv` 启动持久服务，并重新探测其 `api_url`；
  不要传 `--exit-after-browser`。`serve` 使用临时端口时，重新探测必须显式传
  `--api-url <serve.api_url>`；省略它只会检查默认 8766，不能证明启动成功。记录本次拥有的
  进程、端口和日志，有限次轮询 `/health`；收尾时只停止本次启动的进程。
- `workspace_mismatch`：停止，不得连接该 API。
- `runtime_not_found`：停止并要求用户安装 PlanList 或设置 `PLANLIST_HOME`。
- `runtime_invalid`、`api_incompatible`：停止并报告，不尝试其他工程。

连接后依次调用：

```text
GET /health
GET /workspace
GET /workspace/check
```

确认 `integrity: "ok"`、`workspace_path` 等于当前工程、`schema_version: 3`、
`structure.ok: true`。结构检查失败时先报告 API 返回的问题，不猜数据库内部状态。

以真实工程启动 runtime 时，PlanList 可能自动创建并初始化该工程的 `.planlist`；启动后先
重新探测并确认 `/workspace`，不要对同一目录再调用 `/hub/initialize`。需要从宿主创建另一个
工程时，使用“新建 PlanList 工程…”或 `POST /hub/initialize`。禁止 Agent 手工创建数据库
或定位文件。

## 固定模型

每个 Topic 固定包含 `C/G/P`：

- `C`：当前状态、事实、范围、阻塞，以及唯一的当前 P/A/T 焦点硬链接。通常只维护一条
  主 `current-state` note；API 允许多个 note，但不是默认工作流。
- `G`：Topic 级目标、原则、全局论证与验证。
- `P`：实际推进树。

合法父子关系：

```text
task -> task | argument | test
argument -> test
test -> test
```

`G/P` 根必须是 task。argument 不能嵌 argument；新的讨论应在同一 task 下建立兄弟
argument，或建立新的嵌套 task。task、argument、test 的 status 只允许：

```text
open | active | blocked | done
```

允许多个节点同时 active。父项不自动聚合或传播 done。

稳定身份只使用 `id` 或：

```text
ENT:<space-key>.<topic-key>.<C|G|P>.<entry-key>
```

显示编号会随重排变化，不能作为长期 ID。

## Current State 聚焦

Topic 的 C Section 自身保存一个可空 `focus_entry_id`，不要为此创建额外 C note。

- 焦点只能指向同一 Topic 的 G/P 中 `task|argument|test`。
- 其他 C note 继续描述事实、范围、阻塞和计划调整。
- API 返回的标题、code、ref、status 是实时派生的，不复制进 C。
- 切换推进条目时更新焦点；切换异常时先读当前状态，禁止猜测目标。
- 目标归档或硬删除时服务端会清空焦点。
- unarchive 只恢复归档状态，不自动恢复旧焦点；需要继续处理时重新显式设置焦点。

读取：

```text
GET /topics/{topic_id}/current-state
```

设置或清空：

```text
PUT /topics/{topic_id}/current-state/focus
{"request_id":"focus:entry:step","expected_revision":12,"entry_id":"entry_..."}
```

清空时 `entry_id` 必须显式为 `null`。

## 高频协作循环

1. 选择范围：完全无关方向用新 Space；同一方向的新设计点用新 Topic；当前计划的未来支线用
   嵌套 task。
2. 建立或修改 Sx：先在目标 task 写简短方案、完成标准和下一步，再按需要递归拆分。
   同一父项下当前直接待推进的 Sx 默认收敛到 4～5 个左右（软上限），不要一次平铺大量未来
   待推进点。
3. 精确绑定 Ax：创建 argument 前取得目标 Sx 的 id/ref/revision，创建后核对 `parent_ref`。
   Ax 保存论点、反例、锁定决策、约束和被拒方案，不保存聊天全文。
   `arguments` / `decisions` / `constraints` 只要求是 JSON 数组；元素可用字符串或对象，
   由 Agent 在同一论证内保持自解释的一致结构。被拒方案也放 `arguments`，需要机器判别时
   用对象显式写 `status` / `reason`。
4. 建立 Tx：测试可以挂在 task、argument 或父 test 下。预期、实际和证据都写入同一个 test。
5. 更新焦点：开始处理某个 Sx 时，将它或当前 Ax/Tx 设为 C 焦点。存在多个 active 时，
   以焦点表示用户当前正在推进的条目。
6. 记录结果：状态走 Entry PATCH，核心 data 走 `/data`，专业细节走 `agent.*` extension。
7. 用户决定 Sx 是否完成。Agent 可以根据事实建议，但不能仅凭子项状态把父项自动设为 done。

建立步骤时优先让人一眼看清当前阶段：超过 4～5 个待推进点时，先归并成更高层步骤，或只建立
当前批次，等推进到边界后再递归展开。软上限不是 API 约束，也不限制 Ax/Tx、Entry 数量或用户
明确要求的细分；真实依赖确需更多时可超过，但仍应通过分组或嵌套控制当前层一次展示的待推进点。

## 动态改线与删除

- 普通创建、改正文、改状态直接执行。
- 用户明确要求 move/reorder 时直接执行，并报告新树。
- 大树跨父移动、递归归档或删除含决策/证据的节点前，先展示影响。
- `archive` 是可恢复软归档；`DELETE /entries/{id}` 是当前账本的不可恢复硬删除。
- `unarchive` 只恢复指定目标：Space/Topic 不自动恢复子项；Entry 默认只恢复自身，
  `recursive: true` 才恢复 archived 子树。父 Space/Topic/Entry 仍归档时服务端拒绝。
- 硬删除支持 `recursive`；有子项且未允许递归时服务端拒绝。
- 备份完全由用户决定。skill 可以提示，但不得自动备份，也不得因未备份而拒绝用户明确删除。
- 硬删除会清理当前账本中的子树、关系、焦点、内部历史和悬空相关 ref，但不重写既有
  snapshot/export 文件。

## 写入纪律

- 每个计划域写请求使用唯一 `request_id`；同一 ID 只重放同一意图。
- 写入前读取目标 revision；并发敏感写入传 `expected_revision`。
- revision conflict 后重新读取，不得覆盖重试。
- key 使用稳定、语义化、lower-kebab-case，创建后不可修改。
- 创建、移动或焦点切换后检查返回的 `id`、`ref`、`code`、父项、焦点和 `revision`。
- 不要发送内部字段或猜测 API；未知字段错误必须按当前 schema 修正。
- 带查询参数的读取会拒绝未知、重复或非法值。`search`/`index` 返回
  `truncated: true` 时结果不完整；不得把当前页当作全量短期记忆，应缩小查询或改用
  `topic/tree`、`extract` 做精确完备读取。

## 维护与提取

- 结构检查：`GET /workspace/check`。
- 备份：仅在用户要求时 `POST /workspace/backups`。
- 恢复：先展示明确备份并取得确认，再 `POST /workspace/restore` 且传 `"confirmed": true`。
- `POST /stages/{id}/seal` 是原子阶段封口，不只是标记 Stage：它同时封存该 Space 当前全部
  活跃 Topic、生成仅含这些 Topic 的不可变快照、绑定 `sealed_snapshot_id`，并默认创建下一
  Stage、把指向旧 Stage 的 workspace focus 切到下一 Stage。旧快照永不被重写。
- 正式导出完成后，活跃主题为空；后续工作必须新建 Topic，或由用户明确要求后显式
  `unarchive` 某个旧 Topic。封存 Topic 在恢复前不可写，不会自动恢复 Entry 或旧焦点。
- 提取结果只是短期记忆快照；是否以及如何更新下游长期资源不属于本 skill。
- 用户要求“导出审计包 / 阶段审计包 / 阶段快照包”时，默认执行正式阶段封口导出：

```text
python scripts/export_audit_bundle.py \
  --workspace <current-workspace> \
  --api-url <api-url> \
  --output <audit-output-directory>
```

默认模式选择一个活动 Stage 并执行一次正式封口：封存 Stage 与现存全部活跃 Topic，开启下一
Stage，然后基于服务器上的不可变快照生成 `PSC:` 阶段审计包。只有整个 workspace 恰好有
1 个活动 Stage 时才自动选择；有多个时必须由用户选择并通过 `--stage-ref STG:<space>.<stage>`
指定，禁止猜测。已封存的 Stage 可用同一 `--stage-ref` 从既有快照重建审计包，不会重复
封口或新建 Stage。脚本中途失败时先重读 Stage；若已封存，只重建同一快照，不重复封口。

阶段中途只想只读导出时，显式使用 `--topic-ref TOP:<space>.<topic>` 或
`--space-ref SPC:<space-key>`。这两种是预览模式：`policy.final=false`、
`lifecycle_effect=none`，不会封存 Stage 或 Topic。未显式指定预览范围时，不得用 Topic
预览替代用户要求的正式阶段封口。

所有模式都固定 `format=jsonl`、`include_archived=true`，并通过 `expected_revision` 锁定
快照。阶段快照只含封口前仍活跃的 Topic；这些 Topic 内已归档的 Entry 仍会保留。Topic 预览
在 API 层使用 `scope=subtree` + `filters.topic_id`；Space 预览使用 `scope=space`。不得用
`search`/`index` 的截断结果替代审计包。

只把 `resource-index.jsonl`、`audit-items.jsonl` 和 `source-extraction.zip` 当作不可变
事实源；`review-sheet.jsonl` 是供下游填写的可变核查表。核查表由 Topic、Entry、Claim
三类行组成，task/argument/test 内的结构化声明会被逐项展开，导出器负责验证 audit 项、
Topic/Entry 行和 `claim_path` 的覆盖完整性。

下游接收审计包后，先离线复核：

```text
python scripts/verify_audit_bundle.py --bundle <audit-bundle-directory> \
  --workspace <current-workspace>
```

验证器不连接 API，不接受内部完整性声明；它重算文件、ZIP、JSONL、资源和逐项 source
哈希，并确认 review sheet 仍与 audit items 对齐。`review-sheet.jsonl` 的处理字段可以填写，
但其 `audit_id`、`resource_ref` 和 `source_sha256` 不得改写。
Stage 审计包还必须通过 `policy.final=true`、
`policy.lifecycle_effect=seal_stage_and_topics`、Stage `sealed_revision`、全 Topic 封存和
`closure` 一致性检查；完整性或闭包不一致时不得交付为正式阶段包。

下游实例完成核查后，使用 `--require-review-complete` 验收；未完成、verdict
缺失、需要源码核查却没有 evidence/notes 时停止，不得进入长期资源写入。

## 验收

- 读取：`{"ok": true, "data": {...}}`
- 写入：`{"ok": true, "revision": N, "data": {...}}`
- 错误：`{"ok": false, "error": {"code", "message", "details"}}`

PlanList 只负责结构化短期记忆、关系、焦点和精确提取。下游长期资源的版式、重分析和
写入不属于本 skill。
