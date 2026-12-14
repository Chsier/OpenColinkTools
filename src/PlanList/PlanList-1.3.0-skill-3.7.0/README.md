# PlanList 1.3.0

PlanList 是一个面向 Agent 的本地结构化短期记忆工具。它把人机协作中的临时计划、
约束、论证、测试和当前焦点，从自由 Markdown 中提取为可查询、可审计、可递归展开的
本地数据；人类通过只读网页查看计划，Agent 通过 loopback HTTP API 维护条目。

本目录是可直接分发的独立发布包，包含 PlanList 1.3.0 运行时、配套
`plan-list 3.7.0` Codex Skill、安装说明、版本信息和完整性校验清单。

## 为什么使用 PlanList

普通 Markdown 适合写说明，但不擅长稳定维护任务树、决策依据、验证证据和当前焦点。
PlanList 将短期计划保存到工程本地的 `.planlist/`，让 Agent 可以持续读取和更新同一份
结构化账本，同时让人工审阅保持在只读页面中。

核心特征：

- 使用 Space 和 Topic 隔离不同计划范围。
- 每个 Topic 固定包含 C/G/P：当前状态、目标与原则、实际推进树。
- 支持递归 `task`、`argument` 和 `test`，并保留合法父子关系。
- 使用 `open`、`active`、`blocked`、`done` 表示推进状态。
- 维护唯一的当前焦点，避免“正在做什么”只存在于聊天上下文中。
- 所有写入通过本地 HTTP API，网页不提供破坏性编辑入口。
- 数据默认保存在工程本地，不依赖云端服务。

## 发布包内容

| 路径 | 用途 |
| --- | --- |
| `PlanList/` | 可独立运行的本地网页与 HTTP API |
| `skill/plan-list/` | 面向 Codex 的维护 Skill 与脚本 |
| `INSTALL.md` | 首次安装、环境变量、升级与校验步骤 |
| `VERSION.json` | 应用、schema 和 Skill 版本信息 |
| `SHA256SUMS.txt` | 发布包逐文件 SHA-256 清单 |
| `README.md` | 本发布包的总览和使用入口 |
| `LICENSE` | MIT 许可证 |

运行时的进一步说明位于 [PlanList/README.md](PlanList/README.md)。

## 环境要求

- Windows 10 或 Windows 11
- Python 3.12 或更高版本
- Microsoft Edge 或 Google Chrome
- 使用 Agent Skill 时，需要 Codex Skill 目录

PlanList 后端只使用 Python 标准库，不需要额外安装 pip 包。

## 快速开始

1. 保留完整目录结构进行解压。
2. 运行 `PlanList\打开PlanList.cmd`。
3. 选择或传入一个工程目录。
4. 通过网页查看该工程 `.planlist/` 中的计划。

直接指定工程：

```powershell
.\PlanList\打开PlanList.cmd "D:\Work\ExampleProject"
```

首次打开尚未初始化的工程时，PlanList 会创建 schema 3 的 `.planlist/` 数据目录。
完整的 `PLANLIST_HOME` 设置和 Codex Skill 安装步骤见 [INSTALL.md](INSTALL.md)。

## 工作方式

PlanList 将人工查看与 Agent 写入分离：

- 人类页面只负责读取和展示计划，不直接修改 SQLite。
- Agent 使用 `127.0.0.1` 上的 JSON API 创建和更新条目。
- 每个工程拥有独立 `.planlist/`，备份和导出也保存在该工程内。
- 运行时只接受 schema 3，不自动迁移旧 schema 或旧 PlanMD 数据。

主要接口包括：

```text
GET    /health
GET    /workspace
GET    /workspace/check
GET    /topics/{topic_id}/tree
POST   /topics/{topic_id}/entries
PATCH  /entries/{entry_id}
POST   /spaces/{space_id}/extract
```

完整 API 契约见
[api.openapi.yaml](PlanList/schemas/api.openapi.yaml)，JSON Schema 见
[planlist.schema.json](PlanList/schemas/planlist.schema.json)。

## 安全边界

- HTTP 服务只监听回环地址，不绑定公网网卡。
- 页面不提供计划写入按钮，写入动作由 Agent API 承担。
- 不包含遥测、云端同步或公网上传逻辑。
- Agent 不应直接操作 SQLite、WAL、备份或导出文件。
- 每个工程使用自己的 `.planlist/`，运行时不扫描无关工程。
- 发布包不包含 `__pycache__`、`.runtime`、用户 `.planlist` 或测试数据。

## 完整性校验

发布压缩包外侧提供独立的 `.zip.sha256`，包内 `SHA256SUMS.txt` 覆盖除自身以外的全部
发布文件。校验方法：

```powershell
Get-Content SHA256SUMS.txt | ForEach-Object {
  $parts = $_ -split "  ", 2
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $parts[1]).Hash.ToLower()
  if ($actual -ne $parts[0]) { throw "Hash mismatch: $($parts[1])" }
}
```

## 版本与兼容性

| 项目 | 版本 |
| --- | --- |
| PlanList Application | 1.3.0 |
| PlanList Schema | 3 |
| PlanList Codex Skill | 3.7.0 |
| Minimum Python | 3.12 |
| Platform | Windows |

## 文档入口

- [安装、升级与校验](INSTALL.md)
- [运行时与 API 概览](PlanList/README.md)
- [Codex Skill](skill/plan-list/SKILL.md)
- [OpenAPI 契约](PlanList/schemas/api.openapi.yaml)
- [PlanList JSON Schema](PlanList/schemas/planlist.schema.json)

## 许可证

本项目采用 [MIT License](LICENSE)。再分发时请保留许可证文本和版权声明。

PlanList 适合需要长期保留结构化短期计划的单机工程。它不是云笔记、团队协作数据库，
也不替代长期架构文档或正式问题跟踪系统。
