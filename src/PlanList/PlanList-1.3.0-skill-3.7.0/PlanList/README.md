# PlanList 1.3.0

PlanList 是面向 Agent 的本地结构化短期记忆。人类通过只读 HTML 预览计划，Agent 通过
loopback HTTP API 维护 SQLite 条目。

## 启动

双击 `打开PlanList.cmd`，或指定工程目录：

```powershell
.\打开PlanList.cmd "D:\Work\ExampleProject"
```

未显式指定时，启动器会依次检查 `PLANLIST_WORKSPACE`、当前目录及其父目录中的 `.planlist`，
最后提示输入工程路径。

关闭预览网页后，本地服务按 500ms 心跳和 1.5s 超时自动退出。

## 工程数据

首次打开工程时创建：

```text
<workspace>/.planlist/
|-- planlist.sqlite3
|-- workspace.json
|-- backups/
`-- exports/
```

PlanList 只接受全新 schema 3，不自动迁移旧 schema 或旧 PlanMD 数据。

## 页面能力

- Space/Topic 隔离和归档分区。
- Topic 固定 C/G/P 结构。
- 递归 task、argument 和 test。
- P/A/T 四状态标签与当前焦点高亮。
- 最近工程、工程切换和新建标准 `.planlist` 模板。
- 只读预览；所有写入由 Agent 通过 HTTP API 完成。

## API

启动后页面显示的地址通常形如：

```text
http://127.0.0.1:<port>/api/v1
```

核心端点：

```text
GET    /health
GET    /workspace
GET    /workspace/check
GET    /topics/{topic_id}/tree
POST   /topics/{topic_id}/entries
PATCH  /entries/{entry_id}
POST   /spaces/{space_id}/extract
```

完整接口见：

- `schemas/api.openapi.yaml`
- `schemas/planlist.schema.json`
- 发布包中的 `skill/plan-list/references/api.md`

## 安全边界

- 服务仅监听 `127.0.0.1`。
- 浏览器页面不提供 POST/PATCH/DELETE 控件。
- Agent 不直接操作 SQLite、WAL 或备份文件。
- 运行时不扫描兄弟工程，也不复用其他工程的 `.planlist`。

安装、Skill 配置、升级和 SHA-256 校验说明见发布包根目录的 `INSTALL.md`。
