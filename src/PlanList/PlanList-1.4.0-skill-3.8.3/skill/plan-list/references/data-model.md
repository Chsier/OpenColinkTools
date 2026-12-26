# PlanList 数据模型

## 本地目录

目标工程通常包含：

```text
<workspace>/
`-- .planlist/
    |-- planlist.sqlite3
    |-- planlist.sqlite3-wal
    |-- planlist.sqlite3-shm
    |-- workspace.json
    |-- backups/
    `-- exports/
```

`.planlist` 是当前工程的短期记忆目录。数据库、WAL、workspace 定位文件、备份和导出均由
应用管理；Agent 只经 API 操作，不手工编辑这些文件。外层 Git 默认排除该目录。

## 资源层级

```text
Workspace
`-- Space
    |-- Stage
    `-- Topic
        |-- C
        |-- G
        `-- P
```

| 资源 | 作用 | 身份 |
| --- | --- | --- |
| Workspace | 一个工程下的 `.planlist` | SQLite workspace |
| Space | 隔离计划空间，可 fork 历史 | `key` + `SPC:` ref |
| Stage | 阶段边界、封口快照与下一阶段起点 | `key` + `STG:` ref |
| Topic | 可独立推进的设计点 | `key` + `TOP:` ref |
| Entry | C/G/P 内条目 | Section 内 `key` + `ENT:` ref |

完全无关的新计划放入新 Space。同一 Space 内不同设计点使用 Topic。需要平行实验或继承历史时
fork Space。不要用多个全局根任务模拟隔离。

## Topic 固定结构

| Section | 用途 | 根规则 | 子层级 | 核心 data |
| --- | --- | --- | --- | --- |
| `C` | 当前状态 | note | 扁平 | `facts`, `scope`, `blockers` |
| `G` | Topic 总控 | task | 与 P 相同 | task progress 字段 |
| `P` | 推进进度 | task | 与 G 相同 | task progress 字段 |

`G` 管理整个 Topic 的全局原则、跨任务论证和验证；`P` 管理实际推进。两者结构相同。

### C 的日常约定

C 区允许 API 创建多个 `note`，但默认只维护一条主 `current-state` note，用它承载当前事实、
范围、阻塞和计划变化。只有用户明确要求拆分状态时才增加其他 note。

C Section 自身有一个可空 `focus_entry_id`，用于保存当前 P/A/T 焦点。它不是 Entry，不会
创建额外 C note，也不复制目标标题、正文或状态。API 读取时实时解析目标的 ref、code、title、
type 和 status。

焦点约束：

- 必须位于同一 Topic。
- 只能指向 G/P 中的 `task`、`argument` 或 `test`。
- 目标归档或当前账本硬删除时自动清空。
- 每个 Topic 最多一个 C 焦点。

## Entry 类型

| `type` | 核心 data | 说明 |
| --- | --- | --- |
| `note` | 取决于 Section | C 普通正文 |
| `task` | `completed`, `active`, `next`, `blockers` | G/P 计划节点 |
| `argument` | `arguments`, `decisions`, `constraints` | 论点、决策、约束同条保存 |
| `test` | `expected: string`, `actual: string`, `evidence: object[]` | 测试组、用例或嵌套检查 |

不存在独立 `decision`、`constraint` 或 `evidence` Entry type。

`argument` 的 `arguments`、`decisions`、`constraints` 只要求 JSON 数组；元素可为字符串或
JSON object，由 Agent 在当前论证内采用一致、自解释的结构。被拒方案仍保存在
`arguments`，需要脚本判别时可在对象元素中写 `status`、`reason` 等说明字段（这些不是新的
固定顶层字段）。

## 合法父子矩阵

| 父条目 | 允许子条目 |
| --- | --- |
| 无父项 | G/P 根只能是 task |
| `task` | task, argument, test |
| `argument` | test |
| `test` | test |

C 不允许父子层级。跨 Section 父子关系非法。条目不能移动到自身后代。

以下情况必须由 API 拒绝：

- G/P 根是 argument 或 test。
- argument 挂到 argument 下。
- argument 或 task 挂到 test 下。
- test 没有 task、argument 或父 test。
- C 出现子项。

## 编号

编号根据当前未归档兄弟顺序由后端派生：

```text
G1
G1.1
G1.A1
G1.A1.T1
G1.A1.T1.T1

S1
S1.1
S1.A1
S1.A1.T1
S1.T1.T1
```

- G task 根使用 `G1`, `G2`。
- P task 根使用 `S1`, `S2`。
- task 子 task 递归追加 `.1`, `.2`。
- argument 对父 task 编号为 `.A1`, `.A2`。
- test 对父 task/argument/test 编号为 `.T1`, `.T2`。

重排会改变 `code`。长期引用必须使用 stable `key`、`id` 或 `ref`，不能把 `S1.A1` 当 ID。

## 稳定 ref

```text
ENT:demo.main.C.current-scope
ENT:demo.main.G.global-policy
ENT:demo.main.P.reconnect-boundary
ENT:demo.main.P.reconnect-test
```

Section 是物理位置，type 是语义角色。位于 G 的 argument 仍使用 `.G.`。同一 Section 内 key
唯一，因此完整 ref 唯一。

跨页面关系使用：

- `related_refs`：同 workspace 内的页面或条目引用，也可保存外部引用。
- `source_refs`：源码、文档、命令或证据位置。
- relation API：需要明确 `references/supports/contradicts/depends_on` 语义时。

## 固定字段与扩展

基础字段走 Entry PATCH：

```text
title
status
text
source_refs
related_refs
```

核心 `data` 走 `PATCH /entries/{entry_id}/data`，且只允许当前 Entry type 的字段。

Agent 自定义结构走：

```text
PUT|PATCH|DELETE /entries/{entry_id}/extensions/{namespace}
```

namespace 必须匹配 `agent.<name>`。payload 顶层必须为 JSON object。脚本可用 namespace 找到
扩展，Agent 可在 payload 内保留专业细节。

其中 `agent.diagram` 是只读页面识别的流程图扩展：package 的 `schema_version` 为 `1`，
`payload` 包含 `title`、可选 `description`、`nodes` 与 `edges`。节点字段为
`id`、`title`、可选 `detail`、`column`、`row`、`tone`；连线字段为 `from`、`to`、可选
`label` 与 `style`（`solid|dashed`）。页面用 SVG 直接渲染，不执行 HTML 或脚本；结构无效时
退回显示原始 Agent 扩展 JSON。

不可通过普通 PATCH 修改：

```text
id
public_id
space_id
topic_id
section_id
section
type
parent_id
key
sort_key
code
created_revision
created_at
origin_entry_id
archived_at
```

`parent_id` 只能通过 move 修改；顺序只能通过 move/reorder 维护。

## 状态

P/A/T 使用专用执行字段 `status`：

| 值 | 标签 | 含义 |
| --- | --- | --- |
| `open` | 未开始 | 尚未开始执行 |
| `active` | 进行中 | 正在推进 |
| `blocked` | 阻塞 | 当前无法继续 |
| `done` | 已完成 | 用户确认完成或验证通过 |

`task`、`argument`、`test` 不接受 `cancelled`。`note` 和 Topic 继续使用通用集合：

```text
open | active | blocked | done | cancelled
```

Space：

```text
active | archived
```

Stage：

```text
active | sealed
```

Stage 封口不是单纯改状态，而是阶段切换边界：

- `POST /stages/{id}/seal` 原子封存当前 Stage 与当前 Space 的全部活跃 Topic。
- Topic 沿用既有 `archived_at` 字段表示封存，不新增 Topic 状态或数据库表。
- Stage 快照只包含本次被封存的 Topic，以及它们当前全部 Entry（含此前已归档 Entry）。
- 默认自动创建下一 Stage，workspace focus 若指向旧 Stage 则切到下一 Stage。
- 已封存 Topic 在显式 `unarchive` 前只读；恢复后在下一 Stage 修改并再次封口，会生成新快照，
  旧快照保持不变。
- 已经在封口前手工归档的 Topic 不会被重新纳入本次 Stage 快照。

父 task/test 不自动聚合并改写子项执行状态。HTML 在树标签与详情中显示 P/A/T 的 `status`；
API 只返回 `children_summary` 和软 `warnings`。

## 历史与并发

- 每次写操作递增 Space `head_revision`。
- `request_id` 提供幂等回执。
- `expected_revision` 提供乐观并发检查。
- Entry history 记录变更。
- Space fork 可从指定历史 revision 克隆隔离分支。
- Stage seal 在同一事务中封存 Stage 与活跃 Topic、绑定不可变快照并写入 Stage/Topic 事件；
  任一步失败都整体回滚。同一 `request_id` 重放返回原回执。

## 归档、恢复与硬删除

软归档使用：

```text
POST /entries/{entry_id}/archive
```

恢复使用：

```text
POST /spaces/{space_id}/unarchive
POST /topics/{topic_id}/unarchive
POST /entries/{entry_id}/unarchive
```

恢复只清除目标自身的 `archived_at`。Space/Topic 不自动恢复子项，Entry 默认只恢复自身；
`recursive: true` 才恢复 archived 子树。父级仍归档时拒绝恢复。恢复不会重建旧焦点。

当前账本硬删除使用：

```text
DELETE /entries/{entry_id}
```

请求：

```json
{
  "request_id": "entry:delete:subtree",
  "expected_revision": 18,
  "recursive": true
}
```

语义：

- 有子项且 `recursive=false` 时拒绝。
- 在单个事务中删除目标子树和当前账本内部历史。
- 清理与子树有关的 relation、extension、C 焦点和外部 `related_refs`。
- fork 来源指针由数据库外键清空。
- Space revision 递增，并保存不含业务正文的删除回执。
- 不自动备份；是否备份由用户决定。
- 既有 snapshot/export 文件属于外部历史产物，不会被重写。

## 当前格式

只接受当前 schema 3、当前 ref 格式和当前公开 API。无法识别的数据必须停止处理，不得直接
改库或伪造新字段。数据需要保留时，在新 workspace 外离线整理，再通过当前 API 重新建立。

阶段封口与 Topic 封存复用既有 schema 3 的 `stage`、`topic.archived_at` 和 `snapshot` 结构，
不改变 DDL、不触发迁移，因此既有 `.planlist` 可直接继续使用。
