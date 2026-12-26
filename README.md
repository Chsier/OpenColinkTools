<h1 align="center">OpenColinkTools</h1>

<p align="center">
  <strong>经过审查、可校验的 OpenColink 配套工具发布仓。</strong><br>
  只托管可直接下载与运行的正式发布物，模块、Agent Skill、文档与校验值成套交付。
</p>

<p align="center">
  <img src="src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/badge-version.svg" alt="PlanList 1.4.0">
  <img src="src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/badge-schema.svg" alt="schema 3">
  <img src="src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/badge-skill.svg" alt="plan-list skill 3.8.3">
  <img src="src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/badge-python.svg" alt="Python 3.12+">
</p>

<p align="center">
  <a href="src/PlanList/PlanList-1.4.0-skill-3.8.3.zip"><strong>下载 PlanList 1.4.0</strong></a> ·
  <a href="src/PlanList/README.md">发布说明</a> ·
  <a href="src/PlanList/PlanList-1.4.0-skill-3.8.3/INSTALL.md">安装指南</a> ·
  <a href="src/PlanList/PlanList-1.4.0-skill-3.8.3/PlanList/schemas/api.openapi.yaml">OpenAPI</a>
</p>

![PlanList 只读预览：C/G/P 结构化短期记忆、当前焦点、状态与决策数据](src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/planlist-overview.png)

当前发布是 [PlanList 1.4.0](src/PlanList/README.md)。它把长程开发中的目标、约束、论证、
测试证据和当前焦点写入本地结构化账本。人类只读 HTML 审查，Agent 通过严格 HTTP API
推进；上下文压缩后，Agent 仍能恢复主线。

## PlanList Skill：中长任务，别让 AI 裸奔

任务一拉长，AI 就忘方案、忘决定、忘踩过的坑，开始反复改口；同一个坑踩三遍，本来半天的活拖成三天三夜。

PlanList Skill 把整个过程摆上一块指挥台：目标、决定、证据、当前进度一条不丢；你一眼看清全局，Agent 必须按规则记录和推进。强 Agent 盯盘，执行 Agent 干活，结果回填，偏离就拉回。

它用统一标准格式固定每一步的产物：多个 Agent 和系统部件可以分布式推进，最后按同一套规则集中整合。

中长任务的主动权回到你手里：方向你定，节奏你控，每一步走到哪、卡在哪，你都看得清，也拦得住。任务照样难，但你不必拿返工交学费。

仓库直达：https://github.com/Chsier/OpenColinkTools

## 当前发布

| 模块 | Application | Schema | Agent Skill | 运行环境 |
| --- | --- | --- | --- | --- |
| **PlanList** | `1.4.0` | `3` | `plan-list 3.8.3` | Windows 10/11 · Python 3.12+ |

| 交付物 | 入口 |
| --- | --- |
| 下载与校验 | [ZIP](src/PlanList/PlanList-1.4.0-skill-3.8.3.zip) · [sidecar](src/PlanList/PlanList-1.4.0-skill-3.8.3.zip.sha256) · [包内校验表](src/PlanList/PlanList-1.4.0-skill-3.8.3/SHA256SUMS.txt) |
| 文档 | [发布说明](src/PlanList/README.md) · [模块说明](src/PlanList/PlanList-1.4.0-skill-3.8.3/PlanList/README.md) · [安装指南](src/PlanList/PlanList-1.4.0-skill-3.8.3/INSTALL.md) |
| 契约 | [OpenAPI 3](src/PlanList/PlanList-1.4.0-skill-3.8.3/PlanList/schemas/api.openapi.yaml) · [JSON Schema](src/PlanList/PlanList-1.4.0-skill-3.8.3/PlanList/schemas/planlist.schema.json) |
| Agent Skill | [plan-list 3.8.3](src/PlanList/PlanList-1.4.0-skill-3.8.3/skill/plan-list/SKILL.md) |

## PlanList 是什么

PlanList 面向需要长线推进、频繁改线和跨上下文协作的开发任务。它把“现在做到哪里、为什么
这样做、下一步是什么、验证到什么程度”写进 C/G/P 结构化账本：

- `C` 当前状态：事实、范围、阻塞与 Topic 级焦点硬链接。
- `G` Topic 总控：全局目标、原则、跨任务论证与验证。
- `P` 推进进度：可递归的 task 树，挂接 argument 与 test。
- `argument`：论证、锁定决策、约束与被拒方案保存在同一条目。
- `test`：预期、实际和证据随任务或论证一起保存。
- P/A/T 状态：`open / active / blocked / done`，界面直接显示执行情况。

人类只阅读本地 HTML，写入交给 Agent 的 HTTP API。所有写请求携带唯一 `request_id`，
并发敏感写入校验 `expected_revision`，请求字段和查询参数都经过严格校验。

![PlanList 的 agent.diagram 扩展渲染为安全 SVG 流程图](src/PlanList/PlanList-1.4.0-skill-3.8.3/docs/assets/planlist-diagram.png)

## Skill 基本使用方法

PlanList 的 `plan-list` Skill 负责把讨论和推进落到同一份短期记忆账本：

1. **准备初始步骤。** 从项目文档、需求说明中提取设计步骤，或直接带入自己初步设想的目标、
   方案与拆解。
2. **与 AI 讨论并优化步骤。** 让 Agent 结合文档和当前工程，补齐目标、边界、依赖、风险与
   验收标准，再通过 `$plan-list` 写入 P/Sx、A、T 和 C。
3. **高级 Agent 监督，低级 Agent 执行反馈。** 宿主支持多 Agent 编排时，高级 Agent 依据
   PlanList 的目标、焦点和状态分派执行 Agent；执行 Agent 写回实现结果与证据，高级 Agent
   核对依赖、约束和测试后推进下一步。宿主不支持自动派发时，可手动切换 Agent，流程一致。
4. **阶段边界收口。** 用户确认阶段完成后，执行正式审计导出：原子封存 Stage 与活跃 Topic，
   生成带哈希、逐项审计表和核查表的审计包。

PlanList 本身不内置 Agent 调度器；自动派发取决于宿主 Agent 的编排能力。它提供同一份
结构化账本、HTTP API 与 Skill 约束，让参与协作的 Agent 始终对齐同一套目标、焦点与证据。

## 质量门禁

每个发布包在推送前完成版本、完整性、隐私边界与可运行性检查。当前 PlanList 1.4.0 的验证
结果：

| 检查项 | 结果 |
| --- | --- |
| 发布包完整性 | ZIP sidecar 与包内 50/50 文件 SHA-256 全部匹配 |
| Skill 校验 | Skill Creator 校验通过 |
| Windows 启动器 | 解包后在 Windows PowerShell 5.1 下启动通过 |
| 运行时冒烟 | API `1.4.0`、schema `3`、SQLite `integrity=ok`、`structure.ok=true` |
| 静态资源 | HTML、CSS、JavaScript 均返回 `200` |
| 隐私边界 | 不含 tests、`.runtime`、Python 缓存、私有 `.planlist` 或未开源组件 |

当前 ZIP SHA-256：

```text
7c028dc334b02954d9afa85415611862ab0b2679f45f9bd69cec3f7927b1adde
```

## 快速开始

1. 下载并解压 [PlanList-1.4.0-skill-3.8.3.zip](src/PlanList/PlanList-1.4.0-skill-3.8.3.zip)。
2. 双击 `PlanList-1.4.0-skill-3.8.3\PlanList\打开PlanList.cmd`，输入已有工程目录。

也可以在 PowerShell 中直接启动：

```powershell
.\PlanList-1.4.0-skill-3.8.3\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

安装配套 Agent Skill：

```powershell
Copy-Item -Recurse -Force `
  '.\PlanList-1.4.0-skill-3.8.3\skill\plan-list' `
  "$env:USERPROFILE\.codex\skills\plan-list"
```

安装、Python 选择、数据目录、阶段封口和故障排查见
[INSTALL.md](src/PlanList/PlanList-1.4.0-skill-3.8.3/INSTALL.md)。

## 仓库结构

```text
OpenColinkTools/
├─ src/
│  └─ PlanList/
│     ├─ README.md
│     ├─ PlanList-1.4.0-skill-3.8.3/
│     ├─ PlanList-1.4.0-skill-3.8.3.zip
│     └─ PlanList-1.4.0-skill-3.8.3.zip.sha256
├─ doc/
├─ pyproject.toml
└─ uv.lock
```

每个工具在 `src/<ToolName>/` 下维护版本目录、ZIP、SHA-256 sidecar、说明文档和配套 Skill。
本仓库只承接发布与审计，功能开发留在各工具自己的工作区。

## 本地维护

```powershell
uv sync --python 3.12.12
uv sync --check
```

## License

[MIT](LICENSE)
