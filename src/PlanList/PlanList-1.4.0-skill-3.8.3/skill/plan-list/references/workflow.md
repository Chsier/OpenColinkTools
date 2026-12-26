# PlanList Agent 工作流

## 1. 锁定当前工程

先取得当前工程绝对路径。PlanList 数据只能来自该目录下：

```text
<workspace>/.planlist/planlist.sqlite3
```

不得扫描其他目录，也不得连接“看起来相似”的其他工程。

运行：

```text
python scripts/runtime_probe.py --workspace <workspace>
```

用户或当前工程已经明确提供 runtime 时，首次探测直接追加
`--runtime <explicit-runtime-path>`，不要先省略它制造一次失败探测。

发现顺序固定：

1. 明确 API URL。
2. `GET /workspace` 返回的 `workspace_path` 必须等于当前工程。
3. API 不在线时查 `PLANLIST_HOME`。
4. 仍没有时查已安装的 `plan-list`/`plan_list` 命令。
5. 全部不存在时停止，要求用户安装或配置。

不得递归搜索磁盘，不得把其他工程的运行中服务当作当前工程。

`runtime_probe.py` 返回：

- `api_ready`：直接进入 API 验证。
- `launch_required`：只通过返回的 runtime/launcher 启动，启动后重新探测。交互式 HTML
  预览可使用 launcher；纯 API 长流程应使用 runtime 的持久 `serve` 入口，并禁用
  `--exit-after-browser`，避免在没有浏览器心跳时自动退出。
- `workspace_mismatch`：停止。
- `runtime_not_found`：停止并要求安装。
- `api_incompatible`：当前服务过旧或不符合契约，停止。

无人值守启动时记录本次拥有的进程、实际端口和日志路径，在有限时间内轮询 `/health`；
连接成功后再调用 `/workspace`。任务结束只停止本次拥有的进程，不按端口或命令模糊终止其他
服务。runtime 可能更新应用自己的近期工程列表；该列表只用于宿主 UI，不能作为发现或切换
当前工程的依据。

前台服务的正常停止可能产生非零退出码。不要把 Ctrl+C 的退出码本身当作启动或清理失败；
以本次 PID 消失、本次端口不再监听且没有遗留子进程作为清理通过条件。

Windows 的 venv `python.exe` 可能是启动器（trampoline），真正监听端口的是它派生的子进程。
启动后从 `Get-NetTCPConnection -LocalPort <port> -State Listen` 记录实际监听 PID，并核对
它属于本次启动的进程树；收尾只停止本次启动的父/子 PID，再确认这些 PID 与端口都消失。
不要仅凭端口占用终止无法证明归属的进程。

受控测试或环境明确禁止持久副作用时，只在本次进程环境设置：

```text
PLANLIST_RUNTIME_ROOT=<当前工程内临时 runtime 目录>
PLANLIST_SKIP_OUTER_EXCLUDE=1
```

前者把近期工程状态放回测试边界，后者禁止追加外层 `.git/info/exclude`。不要手工回滚应用
状态，也不要把这两个隔离变量带入普通用户工作流。

若 `launch_required` 返回 `serve`，优先直接使用它的字段。PowerShell 等价形式：

```powershell
$env:PYTHONPATH = '<serve.pythonpath>'
& '<serve.python>' -B -m plan_list serve `
  --workspace '<current-workspace>' `
  --host '<serve.host>' --port <serve.port>
```

其他宿主使用对应的 `PYTHONPATH` 设置语法。启动后以 `<serve.api_url>` 重新运行 probe；
健康检查成功前不要发送计划写入。

自定义端口的复探命令：

```text
python scripts/runtime_probe.py --workspace <current-workspace> --api-url <serve.api_url>
```

不要省略 `--api-url`。probe 默认只检查 `8766`；服务运行在其他端口时，省略该参数会再次返回
`launch_required`，不能据此启动第二个服务。

## 2. 建立可信连接

启动后读取控制台给出的实际 API URL，依次调用：

```text
GET /health
GET /workspace
GET /workspace/check
```

必须满足：

- `integrity: "ok"`。
- `workspace_path` 是当前工程绝对路径。
- `schema_version: 3`。
- `structure.ok: true`。

失败时停止并报告。不要直接打开 SQLite 诊断。

若 runtime 以真实工程启动且该工程尚无 `.planlist`，服务可能按自身规则自动创建标准目录与
数据库。启动后重新探测并核对 `/workspace` 即可；不要在同一个目录随后调用
`POST /hub/initialize`，那会得到“已初始化”错误。只有需要从宿主切换到另一个工程时才使用
新建工程入口。

当工作区位于 Git 仓库内，初始化还可能把当前 `.planlist` 的最小路径规则追加到外层
`.git/info/exclude`，并更新 runtime 的 `.runtime/recent-workspaces.json`。这些是应用维护的
本地状态，不要手工复制、覆盖或回滚；如果用户或执行边界禁止这项副作用，应在启动前停止并
请求处理方式。

## 3. 选择隔离范围

- 完全无关的新方向：新 Space。
- 同一方向内的新设计点：新 Topic。
- 当前计划的未来支线：目标 S task 下的递归 task。
- 平行实验或历史继承：从明确 revision fork 新 Space。

选择已有设计点时，先读 Space/Topic tree 和 revision，沿用 stable ref。

## 4. 建立工作壳

### C

C 默认只维护一条主 `current-state` note，描述当前事实、目标、范围、阻塞和计划变化。
API 允许额外 note，但只有在用户明确要求拆分时才增加。C Section 自身还有一个可空焦点：

```text
GET /topics/{topic_id}/current-state
```

### G

需要全局原则、跨任务决策或全局验证时建立 G task。没有内容时不强制创建 Entry。

### P

先建立根 task，再按当前理解拆分。初始方案保持简短：

- 正文：当前方案和完成标准。
- `active`：正在做什么。
- `next`：下一步。
- `blockers`：阻塞。
- `completed`：已确认完成的内容。

方案会变，不要求一次定完整棵树。

建立或展开步骤树时，同一父 Sx 下当前直接待推进的子步骤默认收敛到 4～5 个左右（软上限），
让人类能记住当前阶段。超过时优先归并为更高层 task，或只建立当前要推进的一批，推进到边界后
再递归展开；不要把尚未确认的所有未来分支一次平铺。软上限不是 API 限制，也不限制 Ax/Tx；
用户明确要求或真实依赖确需更多时可超过，但仍应优先用嵌套分组保持当前层清晰。

## 5. Sx -> Ax -> Tx 循环

用户通常围绕一个 Sx 推进：

1. 读取目标 Sx 的 `id/ref/revision/code`。
2. 把当前粗略方案写入 Sx；必要时递归增加 task，并保持当前层待推进步骤约 4～5 个（软上限）。
3. 需要讨论时，在精确 Sx 下创建 argument。
4. 创建后核对返回的 `parent_ref` 确实是目标 Sx。
5. argument 内聚保存本轮论证：
   - `arguments`：主张、理由、反例、被拒方案和比较。
   - `decisions`：用户锁定的结果。
   - `constraints`：后续实现必须遵守的门禁。
6. 为 Sx 或 Ax 建立 test：
   - 验证整体 Sx 结果时挂在 Sx。
   - 验证 Ax 的某个决策或反例时挂在 Ax。
   - 测试组仍使用递归 test。
7. 测试条目填写 `expected`、`actual`、`evidence`。

`arguments`、`decisions`、`constraints` 在 API 层只要求是 JSON 数组，不规定数组元素必须
是字符串还是对象。Agent 应按当前论证选择一种一致、可读、自解释的元素结构，不要在同一
数组里混用无说明的格式。被拒方案写入 `arguments`；若后续脚本需要判别状态或原因，建议
使用对象元素，例如：

```json
{
  "arguments": [
    "退避间隔按指数增长并封顶 15 秒",
    {"claim": "固定 1 秒间隔", "status": "rejected", "reason": "高负载时恢复过慢"}
  ],
  "decisions": ["最多重连 3 次"],
  "constraints": ["不得无限重试"]
}
```

一个 argument 不能包含另一个 argument。讨论分支应成为同一 task 下的兄弟 Ax；如果分支已经
改变未来工作路径，则建立新的嵌套 Sx。

## 6. 状态与焦点

P/A/T 状态：

| 值 | 含义 |
| --- | --- |
| `open` | 尚未开始 |
| `active` | 正在讨论或执行 |
| `blocked` | 等待用户、决定或外部条件 |
| `done` | Sx 已由用户确认；Ax 讨论已收敛；Tx 已执行并记录结果 |

规则：

- 允许多个 active。
- Sx 不会因子项 done 自动完成。
- Ax 即使结论是拒绝，只要讨论收敛并有记录，也可 done。
- Tx 执行并记录实际结果后即可 done，失败通过 `actual/evidence` 表达。
- 开始推进某个 open Sx 时可把它改为 active。

切换当前处理对象时设置 C Section 焦点：

```text
PUT /topics/{topic_id}/current-state/focus
{
  "request_id": "focus:entry:next-step",
  "expected_revision": 21,
  "entry_id": "entry_..."
}
```

焦点只存 Entry ID，不复制目标内容。需要清空时显式传 `"entry_id": null`。

## 7. 动态改线

### 新增未来路径

在目标 task 下创建更深 task，并更新该 task 的 `next`。新增路径也按当前层 4～5 个待推进点
的软上限组织；分支较多时用嵌套分组，而不是继续平铺。不要改写已有历史来伪装成一直如此。

### 替换方向

- 未锁定的小调整：move/reorder 或 PATCH。
- 已锁定但被新证据推翻：新增 Ax 记录原因，再把新路径作为 Sx。
- 大树需要换父：先展示将移动的子树目标和新父项，用户确认后 move。

### 删除

- 普通“删除节点”默认可恢复 archive。
- 用户明确要求恢复归档对象时才使用对应 `unarchive` 端点。
- Space/Topic unarchive 只恢复目标本身，不自动恢复子项或旧焦点。
- Entry unarchive 默认只恢复自身；只有用户需要整棵 archived 子树时才传
  `"recursive": true`。父 Topic 或祖先 Entry 仍归档时先恢复父级。
- 同一 `request_id` 重放返回原回执；不要为失败尝试复用不同意图。
- 用户明确要求硬删除时使用 `DELETE /entries/{entry_id}`。
- 有子项时传 `recursive: true`，否则服务拒绝。
- 删除含锁定决策或证据的节点前展示影响。
- 备份由用户决定；不能自动备份，也不能因没有备份拒绝用户明确删除。
- 当前账本的子树、关系、焦点、内部历史和悬空相关 ref 会清理；既有 snapshot/export
  文件不重写。

## 8. 阶段完成

“完成”由用户决定。

用户认为阶段完成并要求“导出审计包 / 阶段快照包”时，默认执行正式阶段封口：

1. 读取 Space revision。
2. 调用 `GET /workspace/check`。
3. 通过 API 修复结构问题。
4. 运行 `scripts/export_audit_bundle.py`，不传 `--topic-ref` / `--space-ref`。脚本选择唯一
   活动 Stage，或由用户通过 `--stage-ref` 指定；有多个活动 Stage 时先要求用户选择。
5. 脚本调用 `POST /stages/{id}/seal`：同一事务封存 Stage 与现存全部活跃 Topic，生成仅含
   本阶段活跃 Topic 的不可变快照，默认创建下一 Stage 并切换 workspace focus。
6. 脚本以封口快照生成正式审计包，再用 `verify_audit_bundle.py` 复核，向用户报告 bundle ID、
   Stage、revision、提取 ID、被封装 Topic、下一 Stage 和哈希。

正式导出后是一个新的开始：活跃主题列表为空，旧主题进入“已封存主题”，只读且默认折叠。
后续工作必须新建 Topic，或者由用户明确要求后显式 `unarchive` 某个旧 Topic；恢复不会自动
恢复其归档 Entry 或旧焦点。

阶段中途只需只读查看时，显式使用 `--topic-ref` 或 `--space-ref` 预览。预览不封存 Stage 或
Topic，输出 `policy.final=false`；不要用预览包冒充正式阶段封口。

若服务器封口已成功，但本地下载或打包失败，Stage 可能已经封口。此时不要再次调用无
`expected_revision` 的封口或猜测另起 Stage：读取 Stage，使用同一 `--stage-ref` 重跑导出，
脚本会从 `sealed_snapshot_id` 重建同一审计包，旧快照和既有下一 Stage 保持不变。

只有用户明确要求直接使用 API 封口时，才调用 `/stages/{id}/seal`。`create_next` 默认是
`true`；确认不需要后继 Stage 时才显式传 `false`。封口响应包含 `stage`、`sealed_topics`、
`next_stage` 和 `snapshot`，应报告其中的 `snapshot_id` 与 `sealed_revision`。

## 9. 精确提取

scope：

- `space`
- `stage`
- `subtree`
- `query`

提取文件：

```text
topics.jsonl
sections.jsonl
entries.jsonl
relations.jsonl
manifest.json
snapshot.zip
```

sections 包含 C Section 的当前焦点。提取是短期记忆快照；下游如何映射到长期资源不属于本
skill。

Stage seal 生成的快照只含当次活跃 Topic；这些 Topic 内已归档 Entry 仍保留。已封存 Stage
且使用空 filters、`format: "jsonl"` 时，extract 复用该不可变快照。封存 Stage 若传 filters
或非 JSONL 格式，会返回 `extract.sealed_stage_snapshot_only`；需要筛选时先下载 manifest
和 JSONL，再在外部筛选。此前已归档 Topic 不进入该 Stage 快照；若显式恢复后到下一 Stage
再次封口，才会出现在新快照中，旧快照保持不变。

提取验收：

1. 下载 `GET /extractions/{id}/manifest` 和 `GET /extractions/{id}/download`。
2. 核对 manifest 的 `extraction_id`、`scope`、`stage`、`revision` 与提取记录一致。
3. `content_sha256`：从 manifest 去掉顶层 `extraction_id`、`generated_at`、`manifest`，将
   剩余稳定内容按 UTF-8、`sort_keys=true`、紧凑分隔符 `(",", ":")` 规范化后计算 SHA-256。
4. `file_sha256`：按 `topics.jsonl`、`sections.jsonl`、`entries.jsonl`、
   `relations.jsonl` 顺序，对每个文件依次哈希“文件名 UTF-8 + NUL + 文件字节”。
5. 核对 ZIP 成员为上述四个 JSONL 加 `manifest.json`；ZIP 本身没有写回 manifest 的固定哈希，
   单独计算并报告其 SHA-256。

## 10. 检查、备份与恢复

- 结构检查：`GET /workspace/check`。
- 备份：用户要求时 `POST /workspace/backups`。
- 恢复：展示明确备份，说明覆盖风险，取得确认后传 `"confirmed": true`。

禁止手工复制 SQLite 或绕过 restore API。

## 11. 错误处理

| 错误 | 动作 |
| --- | --- |
| `workspace_mismatch` | 停止；当前 API 不属于当前工程 |
| `runtime_not_found` | 停止；要求安装或配置 PlanList |
| `database.schema_unsupported` | 停止；使用全新 schema 3 workspace |
| `entry.revision_conflict` | 重读 revision 和目标后重试 |
| `entry.placement_invalid` | 按父子矩阵修正或 move |
| `entry.has_children` | 递归处理，或明确改用递归删除 |
| `entry.not_archived` / `topic.not_archived` / `space.not_archived` | 目标未归档；不要伪造恢复 |
| `entry.parent_archived` / `topic.archived` | 先恢复父级，再恢复子项 |
| `request.unknown_query` | 删除未知查询参数并核对 API 手册 |
| `request.query_invalid` | 修正重复参数、整数范围或布尔值 |
| `focus.topic_mismatch` | 只能选择当前 Topic 的 P/A/T |
| `focus.section_invalid` | 焦点只能指向 G/P 的 task/argument/test |
| `focus.entry_archived` | 先恢复或选择其他条目 |
| `stage.already_sealed` | 读取既有 Stage 和 `sealed_snapshot_id`；不要重复封口 |
| `stage.selection_required` | 有多个活动 Stage；让用户选择后传 `--stage-ref` |
| `extract.sealed_stage_snapshot_only` | 已封存快照不可重算；下载后在外部筛选 |
| `entry.related_ref_not_found` | 修复引用或移除悬空 ref |
| `restore.confirmation_required` | 先取得用户明确确认 |
| `api.method_not_allowed` | 检查 method 和路径 |

连接、revision、审计包损坏和清理故障的完整演练顺序、退出码与恢复门禁见
[failure-recovery.md](failure-recovery.md)。

## 12. 人类预览

HTML 只读，用于：

- 选择 Space/Stage/Topic/Entry。
- 查看 C/G/P 树和 P/A/T 状态。
- 查看 C 当前焦点并点击跳转。
- 查看关系、扩展、历史和悬空 ref。
- 选择和切换最近 workspace。

人类不通过编辑器修改计划；变化回到 Agent 和 HTTP API。

## 13. 搜索与截断

`search` 和 `index` 是快速定位工具，不保证一次返回全量结果。响应
`truncated: true` 时：

1. 缩小 `q`、`space_ref` 或 `stage_ref` 范围。
2. 分次查询时逐次核对稳定 `ref`，避免把重复项当新项。
3. 需要阶段级完备数据时使用 `topic/tree` 或 `extract`。

## 14. Windows 中文写入

通过 PowerShell 调用 Python 或 HTTP API 时，显式统一编码。可设置
`$env:PYTHONUTF8="1"`，或把请求写成明确的 UTF-8 JSON 文件并使用
`Content-Type: application/json; charset=utf-8`。不要把含中文的 Python 源码未经编码检查直接
通过管道传给另一个 Python 进程。出现乱码时停止继续写入，重新读取目标，并用新 `request_id`
修正后核对。
