# PlanList

PlanList 是 OpenColinkTools 中的结构化短期计划与审计资源。它把 Agent 的任务树、
决策依据、验证证据、当前焦点和阻塞状态保存为工程本地的 schema 3 数据，让人类通过
只读网页审阅计划，让 Agent 通过 loopback HTTP API 维护计划。

本目录只托管已经审计、可供发布的 PlanList 版本，不承接功能开发。功能开发、调试和
源代码试验应在 PlanList 源工程完成，确认版本、测试和发布边界后再以新的版本目录进入
这里。

## 当前版本

当前发布资源：

| 项目 | 值 |
| --- | --- |
| 资源名称 | PlanList |
| Application | 1.3.0 |
| Schema | 3 |
| Codex Skill | 3.7.0 |
| 最低 Python | 3.12 |
| 平台 | Windows 10/11 |
| 发布目录 | `PlanList-1.3.0-skill-3.7.0/` |
| ZIP | `PlanList-1.3.0-skill-3.7.0.zip` |

ZIP SHA-256：

```text
5d0e64d06277003b1ff82236a08273a6ca85e04acea390f3237c8a147660389e
```

## 目录结构

```text
src/PlanList/
|-- README.md
|-- PlanList-1.3.0-skill-3.7.0/
|   |-- README.md
|   |-- INSTALL.md
|   |-- LICENSE
|   |-- VERSION.json
|   |-- SHA256SUMS.txt
|   |-- PlanList/
|   `-- skill/plan-list/
|-- PlanList-1.3.0-skill-3.7.0.zip
`-- PlanList-1.3.0-skill-3.7.0.zip.sha256
```

这里有意保留两层 README：

- 当前文件是仓库模块入口，说明版本选择、发布形式、审计状态和维护约定。
- [发布包内 README](PlanList-1.3.0-skill-3.7.0/README.md) 随解压目录和 ZIP 分发，
  面向最终使用者介绍产品能力、安装和安全边界。

## PlanList 解决什么问题

自由 Markdown 适合记录说明，但很难稳定表达递归任务、决策理由、测试证据和当前执行
焦点。PlanList 为每个工程建立独立的 `.planlist/`，使用固定模型维护短期计划：

- `Space` 和 `Topic` 划分计划范围。
- 每个 Topic 固定包含 C/G/P：当前状态、目标与原则、实际推进树。
- P 树支持 `task`、`argument` 和 `test` 的合法递归关系。
- 条目状态使用 `open`、`active`、`blocked`、`done`。
- Topic 的 C Section 保存唯一当前焦点。
- 人工页面只读，Agent 通过 HTTP API 写入。
- 备份、提取和审计资源都留在工程本地。

PlanList 不替代长期架构文档、正式问题跟踪系统或团队协作文档。

## 快速使用

### 1. 校验 ZIP

在 `src/PlanList` 下运行：

```powershell
$zip = ".\PlanList-1.3.0-skill-3.7.0.zip"
$record = (Get-Content -Raw ".\PlanList-1.3.0-skill-3.7.0.zip.sha256").Trim()
$expected = ($record -split "\s+", 2)[0].ToLower()
$actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLower()
if ($actual -ne $expected) { throw "PlanList ZIP hash mismatch" }
```

### 2. 选择使用方式

直接使用已解压目录：

```powershell
.\PlanList-1.3.0-skill-3.7.0\PlanList\打开PlanList.cmd "D:\Work\ExampleProject"
```

或解压 ZIP 后运行：

```powershell
$dest = "D:\Tools\PlanList-1.3.0"
Expand-Archive -LiteralPath ".\PlanList-1.3.0-skill-3.7.0.zip" -DestinationPath $dest
& "$dest\PlanList\打开PlanList.cmd" "D:\Work\ExampleProject"
```

首次打开尚未初始化的工程时，PlanList 会创建 schema 3 的 `.planlist/` 数据目录。

### 3. 安装 Codex Skill

Skill 位于发布包的 `skill/plan-list/`。完整的环境变量、Skill 安装和升级步骤见
[INSTALL.md](PlanList-1.3.0-skill-3.7.0/INSTALL.md)。

## 运行模型

PlanList 将人机职责分开：

1. 浏览器页面读取并展示当前工程计划。
2. Agent 查询 loopback API，读取 revision、Topic 树和当前状态。
3. Agent 使用带 `request_id` 和 `expected_revision` 的请求更新条目。
4. 所有数据写入工程自己的 `.planlist/`。
5. 网页关闭后，本地服务按浏览器心跳设置自动退出。

常用 API：

```text
GET    /health
GET    /workspace
GET    /workspace/check
GET    /topics/{topic_id}/tree
GET    /topics/{topic_id}/current-state
POST   /topics/{topic_id}/entries
PATCH  /entries/{entry_id}
POST   /spaces/{space_id}/extract
```

完整契约见发布包内的
[api.openapi.yaml](PlanList-1.3.0-skill-3.7.0/PlanList/schemas/api.openapi.yaml)。

## 安全与隐私

- HTTP 服务仅绑定 `127.0.0.1`，不使用公网监听地址。
- 浏览器页面不提供计划写入按钮。
- 发布包没有遥测、云端同步或公网上传接口。
- Agent 不应直接操作 SQLite、WAL、备份或导出文件。
- 每个工程独立维护 `.planlist/`，不扫描无关工程。
- 发布目录不得包含用户计划、真实工作区数据、`.runtime`、缓存或 `__pycache__`。

## 本次发布审计

`PlanList-1.3.0-skill-3.7.0.zip` 已完成以下发布前检查：

- ZIP SHA-256 与旁路 `.zip.sha256` 文件一致。
- ZIP 内 36 个文件与解压目录逐文件内容一致。
- `SHA256SUMS.txt` 覆盖除自身外的全部 35 个发布文件。
- `VERSION.json`、schema 3 和 Skill 版本一致。
- Python 后端 CLI 可导入，前端 JavaScript 通过语法检查。
- 内嵌 runtime 在隔离工程中通过 `health`、workspace 身份和结构检查。
- 未发现高置信度密钥、用户 `.planlist`、`.runtime`、缓存或构建残留。
- 发布包包含 MIT `LICENSE`。

发布包不包含源工程测试套件，因此本次审计验证的是发布件完整性、可启动性和接口结构，
不等同于源工程的完整单元测试结果。

## 发布约定

后续版本建议继续使用独立版本目录，不覆盖既有发布：

```text
PlanList-<application>-skill-<skill>/
PlanList-<application>-skill-<skill>.zip
PlanList-<application>-skill-<skill>.zip.sha256
```

每次更新至少需要：

1. 更新 `VERSION.json` 和发布包 README。
2. 重新生成 `SHA256SUMS.txt`。
3. 重新封装 ZIP 并更新外侧 SHA-256。
4. 校验 ZIP 与解压目录逐文件一致。
5. 运行可启动性、结构、安全和敏感信息检查。

## 文档入口

- [发布包总览](PlanList-1.3.0-skill-3.7.0/README.md)
- [安装、升级与校验](PlanList-1.3.0-skill-3.7.0/INSTALL.md)
- [运行说明](PlanList-1.3.0-skill-3.7.0/PlanList/README.md)
- [Codex Skill](PlanList-1.3.0-skill-3.7.0/skill/plan-list/SKILL.md)
- [OpenAPI 契约](PlanList-1.3.0-skill-3.7.0/PlanList/schemas/api.openapi.yaml)
- [JSON Schema](PlanList-1.3.0-skill-3.7.0/PlanList/schemas/planlist.schema.json)
- [MIT License](PlanList-1.3.0-skill-3.7.0/LICENSE)
