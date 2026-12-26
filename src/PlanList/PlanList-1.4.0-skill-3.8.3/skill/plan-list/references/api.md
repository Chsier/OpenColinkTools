# PlanList HTTP API 手册

Base URL：

```text
http://127.0.0.1:8766/api/v1
```

这是 PlanList 的唯一运行时协议。Agent 的计划操作、维护操作和本地宿主的工程选择/初始化
都使用 HTTP；不要用 CLI 数据子命令、SQLite 查询或手改文件替代端点。

## 1. 对外字段

| 字段 | 含义 |
| --- | --- |
| `section` | `C` / `G` / `P` |
| `type` | `note` / `task` / `argument` / `test` |
| `code` | 服务端派生的显示编号，可为 `null` |
| `key` | 创建后不可变的稳定本地 key |
| `ref` | 稳定完整引用 |
| `status` | P/A/T 的执行状态；四值为 `open|active|blocked|done` |
| `workspace_path` | `/workspace` 返回的当前工程绝对路径，用于防止跨工程误连 |

不要发送或依赖内部字段：

```text
section_role
entry_type
plan_code
argument_code
test_code
sort_key
content_schema_version
```

所有请求对象都严格拒绝未声明字段，返回 HTTP 400 `request.unknown_field`。
查询参数同样严格：未知参数返回 `request.unknown_query`；重复参数、非法整数或非法布尔值
返回 `request.query_invalid`。布尔值只接受 `true|false|1|0`。

## 2. 通用响应

读取：

```json
{"ok": true, "data": {}}
```

普通写入：

```json
{"ok": true, "revision": 12, "data": {}}
```

错误：

```json
{
  "ok": false,
  "error": {
    "code": "entry.placement_invalid",
    "message": "argument 只允许 test 子条目",
    "details": {}
  }
}
```

所有写请求都必须有 `request_id`。并发敏感写入应传 `expected_revision`；成功响应中的
`revision` 是新的 Space head revision。

常用读取端点的 `data` 形状并不完全相同：

| Endpoint | `data` |
| --- | --- |
| `GET /workspace` | 直接包含 `workspace_path`、`schema_version`、`focus`、`focus_ref` |
| `GET /health` | 直接包含 `integrity` 等健康字段 |
| `GET /spaces` | `{"spaces": [...]}` |
| `GET /spaces/{space_id}` | `{"space": {"revision": N, ...}}` |
| `GET /spaces/{space_id}/revision` | `{"revision": N}` |
| `GET /spaces/{space_id}/stages` | `{"stages": [...]}` |
| `GET /stages/{stage_id}` | `{"stage": {...}}` |
| `GET /topics/{topic_id}/tree` | `{"topic": ..., "sections": [...], "revision": N}` |
| `GET /topics/{topic_id}/current-state` | 直接包含 `focus`、`entry_count`、`topic_ref` |
| `GET /entries/{entry_id}` | `{"entry": {...}}` |

## 3. 身份

```text
SPC:<space-key>
STG:<space-key>.<stage-key>
TOP:<space-key>.<topic-key>
ENT:<space-key>.<topic-key>.<C|G|P>.<entry-key>
```

Entry ref 反映物理 Section。即使 Entry 的 `type` 是 argument 或 test，也仍使用其所在的
`.G.`、`.P.` 等 Section。只接受当前 `ENT:` 格式。

## 4. Entry 返回模型

```json
{
  "id": "entry_...",
  "key": "reconnect-boundary",
  "ref": "ENT:demo.reconnect.P.reconnect-boundary",
  "space_ref": "SPC:demo",
  "topic_ref": "TOP:demo.reconnect",
  "parent_ref": "ENT:demo.reconnect.P.main-task",
  "topic_id": "topic_...",
  "parent_id": "entry_...",
  "section": "P",
  "type": "task",
  "code": "S1.1",
  "status": "active",
  "title": "Reconnect Boundary",
  "content": {
    "text": "Body",
    "data": {},
    "extensions": {},
    "source_refs": [],
    "related_refs": []
  },
  "created_revision": 8,
  "updated_revision": 10,
  "children_count": 2,
  "has_children": true
}
```

详情还可能返回 `relations`、`history`、`children_summary` 和 `warnings`。

## 5. 健康、检查和 workspace

| Method | Path | 作用 |
| --- | --- | --- |
| GET | `/health` | SQLite integrity |
| GET | `/workspace` | workspace 元数据、focus 和 schema |
| GET | `/workspace/check` | SQLite integrity + 结构报告 |
| GET | `/workspace/focus` | 读取 focus |
| PUT | `/workspace/focus` | 设置或清空 focus |
| GET | `/refs/resolve?ref=...` | 解析 SPC/STG/TOP/ENT |
| GET | `/index?space_ref=...` | 不含正文的轻量索引；返回 `truncated` |

设置 focus：

```json
{
  "request_id": "focus:switch:runtime",
  "space_id": "space_...",
  "stage_id": "stage_..."
}
```

清空 focus 时只传 `request_id`，或把 `space_id`、`stage_id` 设为 `null`。

`GET /workspace` 必须返回当前工程路径和 schema：

```json
{
  "workspace_path": "D:\\Projects\\Demo",
  "schema_version": 3
}
```

Agent 必须先核对 `workspace_path` 是当前工程，再执行任何写操作。

结构检查成功时，核心形状：

```json
{
  "ok": true,
  "data": {
    "integrity": "ok",
    "structure": {
      "ok": true,
      "spaces_checked": 1,
      "refs_checked": 24,
      "related_refs_checked": 5,
      "errors": []
    }
  }
}
```

### 宿主工程入口

以下端点用于本地 HTML 宿主，不属于 Topic Entry 的 Agent CRUD：

| Method | Path | 作用 |
| --- | --- | --- |
| GET | `/hub/state` | 当前工程、近期工程和 notice |
| POST | `/hub/select` | 切换已有 `.planlist` 工程 |
| POST | `/hub/initialize` | 创建标准空 `.planlist` 并切换 |
| POST | `/hub/recent/remove` | 只从近期列表移除，不删除工程 |

`POST /hub/initialize` 不传 `path` 时由本地宿主打开原生文件夹选择器。受控测试可传绝对路径：

```json
{"path": "D:\\Projects\\Demo"}
```

返回字段：

```text
current       当前工程
recent        近期工程列表
notice        错误提示或 null
initialized   是否创建成功
cancelled     是否由用户取消选择
```

成功时 `initialized: true`，当前工程切换为新目录。取消时 `cancelled: true`。目标已有
`.planlist`、路径不存在或宿主编排失败时返回 `workspace_init_failed` notice，且保持当前
工程不变。`/hub/select` 打开失败返回 `workspace_open_failed` notice，同样保持当前工程。

Hub 请求体：

```json
{"path": "D:\\Projects\\Demo"}
```

`/hub/initialize` 允许空对象 `{}`；其他 Hub 写端点要求非空 `path`。未知字段不会被忽略。

## 6. 工作区备份与恢复

| Method | Path | 作用 |
| --- | --- | --- |
| GET | `/workspace/backups` | 列出 `.planlist/backups/*.sqlite3` |
| POST | `/workspace/backups` | 创建安全备份 |
| POST | `/workspace/restore` | 从指定 `.sqlite3` 恢复 |

创建备份：

```json
{"request_id": "workspace:backup:phase-1"}
```

返回：

```json
{
  "ok": true,
  "data": {
    "backup": {
      "name": "planlist-20261209-120000-000000.sqlite3",
      "path": "D:\\Projects\\Demo\\.planlist\\backups\\planlist-20261209-120000-000000.sqlite3",
      "size_bytes": 57344
    }
  }
}
```

恢复请求：

```json
{
  "request_id": "workspace:restore:phase-1",
  "source": "D:\\Projects\\Demo\\.planlist\\backups\\planlist-20261209-120000-000000.sqlite3",
  "confirmed": true
}
```

`source` 必须是存在的绝对备份路径。必须先取得用户对目标备份的明确确认；缺失
`confirmed: true` 会返回 `409 restore.confirmation_required`。恢复前服务端会创建当前状态的
安全备份，恢复后会重新检查完整性。禁止手工复制或替换正在使用的 SQLite 文件。

## 7. Space

| Method | Path |
| --- | --- |
| GET/POST | `/spaces` |
| GET | `/spaces/{space_id}` |
| GET | `/spaces/{space_id}/revision` |
| POST | `/spaces/{space_id}/fork` |
| POST | `/spaces/{space_id}/archive` |
| POST | `/spaces/{space_id}/unarchive` |

创建：

```json
{
  "request_id": "space:create:demo",
  "key": "demo",
  "name": "Demo",
  "stage_name": "Working",
  "stage_key": "working"
}
```

Fork：

```json
{
  "request_id": "space:fork:experiment",
  "key": "demo-experiment",
  "name": "Demo Experiment",
  "revision": 18
}
```

归档请求：

```json
{"request_id": "space:archive:demo", "expected_revision": 20}
```

恢复请求：

```json
{"request_id": "space:unarchive:demo", "expected_revision": 21}
```

Space 恢复只清除 Space 的归档状态，不自动恢复 Topic、Entry 或旧焦点。

## 8. Stage

| Method | Path |
| --- | --- |
| GET/POST | `/spaces/{space_id}/stages` |
| GET | `/stages/{stage_id}` |
| POST | `/stages/{stage_id}/seal` |

阶段封口：

```json
{
  "request_id": "stage:seal:phase-1",
  "expected_revision": 31,
  "create_next": true,
  "next_stage_key": "phase-2"
}
```

`create_next` 省略时默认为 `true`。这是当前版本唯一的正式阶段封口入口，在一个事务内：

1. 校验 Space revision 和结构完整性。
2. 把当前 Space 所有仍活跃的 Topic 以同一 revision、同一时间戳写入 `archived_at`。
3. 把 Stage 标为 `sealed`，记录 `sealed_revision` 与 `sealed_at`。
4. 生成不可变 Stage 快照：仅包含本次被封存的 Topic，以及这些 Topic 的全部 Entry（含此前
   已归档 Entry）、Section、C 焦点和内部关系；此前已经归档的 Topic 不进入本阶段快照。
5. 把快照绑定到 `stage.sealed_snapshot_id`，写入 Stage/Topic seal 事件。
6. 默认创建下一 Stage，并把指向旧 Stage 的 workspace focus 切到新 Stage。

响应核心形状：

```json
{
  "ok": true,
  "revision": 32,
  "data": {
    "stage": {
      "id": "stage_...",
      "ref": "STG:demo.phase-1",
      "status": "sealed",
      "sealed_revision": 32,
      "sealed_snapshot_id": "ext_...",
      "snapshot_id": "ext_..."
    },
    "sealed_topics": [
      {"id": "topic_...", "ref": "TOP:demo.main", "archived_at": "..."}
    ],
    "next_stage": {
      "id": "stage_...",
      "ref": "STG:demo.phase-2",
      "status": "active"
    },
    "snapshot": {"id": "ext_...", "topic_count": 1}
  }
}
```

不需要后继 Stage 时显式传 `"create_next": false`。此时 `next_stage` 为 `null`；若 workspace
focus 原先指向该 Stage，会保留 Space 级 focus 并清空 `stage_id`。同一 `request_id` 重放
返回原回执，不重复归档或创建 Stage。结构检查失败、revision 冲突或快照写入失败时整个事务
回滚，Stage 与 Topic 均保持原状态。

封口成功后，这些 Topic 在显式 `unarchive` 前只读；新工作应在下一 Stage 新建 Topic，或
由用户明确要求恢复某个旧 Topic。恢复旧 Topic 不会恢复其归档 Entry 或旧 C 焦点。若恢复后
再次封口下一 Stage，它会生成新的快照，旧 Stage 快照保持不变。

## 9. Topic

| Method | Path |
| --- | --- |
| GET/POST | `/spaces/{space_id}/topics` |
| GET/PATCH | `/topics/{topic_id}` |
| GET | `/topics/{topic_id}/tree?depth=100&include_archived=false` |
| GET | `/topics/{topic_id}/current-state` |
| PUT | `/topics/{topic_id}/current-state/focus` |
| POST | `/topics/{topic_id}/archive` |
| POST | `/topics/{topic_id}/unarchive` |

创建：

```json
{
  "request_id": "topic:create:reconnect",
  "key": "reconnect",
  "title": "Reconnect"
}
```

Topic PATCH 只允许 `title` 和 `status`。树按 C/G/P 固定顺序返回，Section 使用 `section`
和 `types`；不要发送或接受 `sort_key`。`include_archived` 默认 `false`，归档 Entry
不会出现在树或计数中；需要核对归档内容时显式传 `include_archived=true`，完整阶段导出则
使用 `extract` 或审计包脚本。

`topics/{topic_id}/tree` 中每个 Section 的 `entries` 只列出该 Section 的顶层根条目；
`entry_count` 统计整个 Section 当前可见的条目总数（包含所有后代，不含归档项）；
每个 Entry 的 `children_count` 只表示其直接子项数。遍历完整树时递归读取 `children`，
不能把 `entry_count` 当作顶层根数量：

```python
def walk(entries):
    for entry in entries:
        visit(entry)
        walk(entry.get("children", []))
```

通过 Stage seal 封存的 Topic 同样使用 `archived_at` 表示封存。
`GET /spaces/{space_id}/topics` 默认只返回活跃 Topic；需要查看已封存主题时传
`include_archived=true`。不存在全局 `/topics` 列表路由。封存 Topic 下不允许写 Entry，
恢复 Topic 后才可继续修改。

C 区允许创建多条 note，但默认只维护一条主 `current-state` note；只有用户明确要求拆分
当前状态时才增加其他 note。

C Section 返回实时派生的 `focus`：

```json
{
  "entry_id": "entry_...",
  "ref": "ENT:demo.main.P.current-step",
  "code": "S1.2",
  "section": "P",
  "type": "task",
  "status": "active",
  "title": "Current step",
  "archived": false
}
```

没有焦点时为 `null`。焦点只能指向同一 Topic 的 G/P 中 `task|argument|test`。

设置：

```json
{
  "request_id": "focus:entry:current-step",
  "expected_revision": 12,
  "entry_id": "entry_..."
}
```

清空必须显式发送 `"entry_id": null`。

Topic 恢复：

```json
{"request_id": "topic:unarchive:reconnect", "expected_revision": 22}
```

只清除 Topic 的归档状态，不自动恢复其 Entry 或旧焦点。

## 10. 创建 Entry

```text
POST /topics/{topic_id}/entries
```

```json
{
  "request_id": "entry:create:retry",
  "expected_revision": 10,
  "key": "bounded-retry",
  "section": "P",
  "type": "argument",
  "status": "active",
  "title": "Bounded Retry",
  "parent_id": "entry_...",
  "content": {
    "text": "Retry must stop at the deadline.",
    "data": {
      "arguments": [],
      "decisions": [],
      "constraints": []
    },
    "extensions": {},
    "source_refs": [],
    "related_refs": []
  }
}
```

规则：

- G/P 根必须是 task。
- task 下允许 task、argument、test。
- argument 下只允许 test。
- test 下只允许递归 test。
- C 不允许父子层级。
- G/P 省略 `type` 时为 `task`；C 省略时为 `note`。
- 编号由服务端生成，禁止写进标题或请求字段。
- `task`、`argument`、`test` 的 `status` 只允许 `open|active|blocked|done`。
- `note` 继续使用通用状态集合 `open|active|blocked|done|cancelled`。

测试创建示例：

```json
{
  "request_id": "entry:create:reconnect-check",
  "expected_revision": 12,
  "key": "reconnect-check",
  "section": "P",
  "type": "test",
  "status": "done",
  "title": "断线重连检查",
  "parent_id": "entry_...",
  "content": {
    "text": "检查有界退避和最终失败路径。",
    "data": {
      "expected": "在最大重试次数后返回明确失败",
      "actual": "测试通过",
      "evidence": [{"kind": "command", "value": "python -m unittest"}]
    }
  }
}
```

Entry 的 `content` 子字段均可省略：`text` 默认空字符串，`extensions`、`source_refs`、
`related_refs` 默认空对象/空数组；`data` 未给出的字段由服务端填入默认值：

| Entry type | `content.data` 默认值 |
| --- | --- |
| C `note` | `facts=[]`、`scope=[]`、`blockers=[]` |
| `task` | `completed=[]`、`active=[]`、`next=[]`、`blockers=[]` |
| `argument` | `arguments=[]`、`decisions=[]`、`constraints=[]` |
| `test` | `expected=""`、`actual=""`、`evidence=[]` |

因此创建 test 可只提供已知部分，例如 `"content": {"data": {"expected": "cap == 15s"}}`；
服务端会补出 `text=""`、`actual=""`、`evidence=[]`。

## 11. Batch

```text
POST /topics/{topic_id}/entries/batch
```

```json
{
  "request_id": "entry:batch:plan",
  "expected_revision": 11,
  "entries": [
    {
      "key": "task-a",
      "section": "P",
      "type": "task",
      "title": "Task A",
      "content": {"text": "A"}
    }
  ]
}
```

一个 batch 包含 1-200 项并在单个事务内提交。`request_id` 与 `expected_revision` 只在外层
提供；不要为每个 item 再构造独立请求。

## 12. Entry 更新

| Method | Path | 允许内容 |
| --- | --- | --- |
| GET/PATCH | `/entries/{entry_id}` | 标题、状态、正文、来源、相关引用 |
| PATCH | `/entries/{entry_id}/data` | 当前 type 允许的核心 data |
| PUT/PATCH/DELETE | `/entries/{entry_id}/extensions/{namespace}` | Agent extension |
| GET | `/entries/{entry_id}/history` | 变更历史 |
| DELETE | `/entries/{entry_id}` | 硬删除 Entry 或子树 |

基础 PATCH：

```json
{
  "request_id": "entry:patch:text",
  "expected_revision": 20,
  "title": "New title",
  "status": "blocked",
  "text": "Updated body",
  "source_refs": ["src/foo.py"],
  "related_refs": ["ENT:demo.reconnect.C.current-state"]
}
```

data PATCH：

```json
{
  "request_id": "entry:data:actual",
  "expected_revision": 21,
  "set": {
    "actual": "passed",
    "evidence": [{"kind": "command", "value": "python -m unittest"}]
  }
}
```

extension namespace 必须匹配 `agent.<name>`。

## 13. 移动、排序、归档与恢复

| Method | Path |
| --- | --- |
| POST | `/entries/{entry_id}/move` |
| POST | `/entries/{entry_id}/reorder` |
| POST | `/entries/{entry_id}/archive` |
| POST | `/entries/{entry_id}/unarchive` |

Move：

```json
{
  "request_id": "entry:move:subtree",
  "expected_revision": 22,
  "parent_id": "entry_..."
}
```

Reorder：

```json
{
  "request_id": "entry:reorder:first",
  "expected_revision": 23,
  "before_id": "entry_..."
}
```

Archive：

```json
{
  "request_id": "entry:archive:subtree",
  "expected_revision": 24,
  "recursive": true
}
```

Unarchive：

```json
{
  "request_id": "entry:unarchive:target",
  "expected_revision": 25,
  "recursive": false
}
```

`recursive` 默认 `false`，只恢复目标 Entry；传 `true` 时恢复目标及仍处于 archived 的子树。
父 Topic 已归档或祖先 Entry 已归档时返回
`topic.archived` / `entry.parent_archived`。恢复不会重建旧 C 焦点。

Hard delete：

```json
{
  "request_id": "entry:delete:subtree",
  "expected_revision": 25,
  "recursive": true
}
```

硬删除不可恢复，会同步清理当前账本的子树、关系、焦点、内部历史和悬空
`related_refs`。不自动备份，也不重写既有 snapshot/export。

## 14. 关系

```text
references | supports | contradicts | depends_on
```

创建：

```json
{
  "request_id": "relation:create:supports",
  "expected_revision": 24,
  "to_ref": "ENT:demo.reconnect.G.global-policy",
  "relation_type": "supports"
}
```

也可以提供 `to_entry_id`，但必须与 `to_ref` 二选一。

删除：

```text
DELETE /entries/{entry_id}/relations/{relation_id}
```

```json
{"request_id": "relation:delete:supports", "expected_revision": 25}
```

## 15. 搜索与提取

搜索与提取：

```text
GET  /spaces/{space_id}/search?q=reconnect&limit=100
GET  /index?space_ref=SPC:demo&limit=200
POST /spaces/{space_id}/extract
GET  /spaces/{space_id}/extractions
GET  /extractions/{id}
GET  /extractions/{id}/manifest
GET  /extractions/{id}/download
```

`search` 与 `index` 的响应都包含 `truncated`。它为 `true` 表示当前响应只含前 `limit` 项，
不是完整集合；Agent 必须缩小查询或使用 `topic/tree`、`extract` 获取完备数据。

提取请求：

```json
{
  "request_id": "extract:phase-1",
  "expected_revision": 27,
  "scope": "query",
  "format": "jsonl",
  "filters": {
    "sections": ["G", "P"],
    "types": ["task", "test"],
    "statuses": ["active", "blocked"],
    "include_archived": false
  }
}
```

可用 filter：

```text
include_archived
sections
types
statuses
updated_since_revision
topic_id
root_entry_id
```

Stage scope 的封存快照复用规则：

- `status=sealed` 且 `format=jsonl`、`filters={}`：返回已有不可变快照，响应中
  `reused=true`。该快照由 Stage seal 原子生成，manifest 的 `filters.include_archived`
  为 `true`，并固定记录 `stage.status=sealed`、`stage.sealed_revision` 和本阶段 Topic 集合。
- 封存 Stage 携带非空 `filters` 或非 `jsonl` 格式：返回
  `409 extract.sealed_stage_snapshot_only`。需要筛选时先下载 manifest/JSONL 后在外部处理。
- 对已封存 Stage 再次调用 `extract` 或重建审计包不会生成新快照，也不会修改旧快照；
  复用响应中的 `revision` 是 Space 当前 head revision，而快照内容仍对应 Stage 的
  `sealed_revision`。正式审计包必须按 `sealed_revision` 验证。

提取验收时下载：

```text
GET /extractions/{id}/manifest
GET /extractions/{id}/download
```

`content_sha256` 对稳定内容规范化 JSON 计算；`file_sha256` 按 topics、sections、entries、
relations 四个 JSONL 的文件名和字节聚合计算。ZIP 会包含这四个 JSONL 与 `manifest.json`，
ZIP 自身应另外计算 SHA-256 并报告。

## 16. 关键错误

| Code | 动作 |
| --- | --- |
| `entry.field_immutable` | 改用正确专用 API |
| `entry.field_subresource_required` | 将 data/extensions/content 拆到专用 API |
| `entry.section_invalid` | 只使用 C/G/P |
| `entry.type_invalid` | 只使用四种 type |
| `entry.execution_status_invalid` | P/A/T 只使用 open/active/blocked/done |
| `entry.has_children` | 有子项时使用 recursive=true，或先处理子项 |
| `entry.placement_invalid` | 修正父子结构 |
| `entry.plan_root_required` | 先建 G/P 根 task |
| `entry.title_generated_code_forbidden` | 标题不得手工编号 |
| `entry.revision_conflict` | 重新读取 revision 后决定 |
| `entry.related_ref_not_found` | 修复相关 ref |
| `focus.entry_id_required` | 切换焦点时必须显式提供 entry_id；清空用 null |
| `focus.topic_mismatch` | 焦点必须位于同一 Topic |
| `focus.section_invalid` | 焦点只能指向 G/P 的 P/A/T |
| `focus.entry_type_invalid` | 焦点只能指向 task/argument/test |
| `focus.entry_archived` | 不允许聚焦已归档 Entry |
| `stage.already_sealed` | 该 Stage 已封口；读取其既有快照，不要再次 seal |
| `extract.sealed_stage_snapshot_only` | 已封存 Stage 只能复用原始快照；下载后在外部分析或筛选 |
| `restore.confirmation_required` | 先取得用户确认再传 `confirmed: true` |
| `restore.integrity_failed` | 停止，不要恢复损坏备份 |
| `workspace.planlist_missing` | 选择包含 `.planlist` 的工程 |
| `workspace.not_found` | 初始化目标目录必须存在 |
| `workspace.already_initialized` | 目标已有 `.planlist`，不会覆盖 |
| `workspace.path_invalid` | 初始化路径必须是绝对路径 |
| `request.unknown_field` | 删除未声明字段并按当前 schema 重试 |
| `database.schema_unsupported` | 停止；使用全新 schema 3 workspace |
| `api.method_not_allowed` | 检查 HTTP method |
