<p align="center">
  <img src="PlanList-1.4.0-skill-3.8.3/docs/assets/planlist-mark.svg" width="76" height="76" alt="PlanList">
</p>

<h1 align="center">PlanList Releases</h1>

<p align="center">
  <strong>面向 Agent 的本地结构化短期记忆。</strong><br>
  以经过 Schema 校验的 C/G/P 计划树，替代容易污染和失真的 Markdown 上下文。
</p>

<p align="center">
  <img src="PlanList-1.4.0-skill-3.8.3/docs/assets/badge-version.svg" alt="PlanList 1.4.0">
  <img src="PlanList-1.4.0-skill-3.8.3/docs/assets/badge-schema.svg" alt="schema 3">
  <img src="PlanList-1.4.0-skill-3.8.3/docs/assets/badge-skill.svg" alt="plan-list skill 3.8.3">
  <img src="PlanList-1.4.0-skill-3.8.3/docs/assets/badge-python.svg" alt="Python 3.12+">
</p>

<p align="center">
  <a href="PlanList-1.4.0-skill-3.8.3.zip"><strong>下载最新发布包</strong></a> ·
  <a href="PlanList-1.4.0-skill-3.8.3/PlanList/README.md">模块文档</a> ·
  <a href="PlanList-1.4.0-skill-3.8.3/INSTALL.md">安装说明</a> ·
  <a href="PlanList-1.4.0-skill-3.8.3/PlanList/schemas/api.openapi.yaml">OpenAPI</a>
</p>

![PlanList 只读预览：递归计划树、分区配色、当前焦点和结构化决策数据](PlanList-1.4.0-skill-3.8.3/docs/assets/planlist-overview.png)

PlanList 将正在执行的目标、ARGUE 结论、测试证据和当前焦点保存为可查询的结构化 Entry。
人类只阅读本地 HTML；Agent 通过严格 HTTP API 写入。它适合长线开发、上下文压缩和阶段交接，
不依赖模型自行维护自由格式计划。

> **底座模型要求：** 至少使用 `deepseekv4.1 flash 1214` 智能水平及以上的底模（包含
> `deepseekv4.1 flash 1214` 本身）。

## 最新版本

| 项目 | 当前值 |
| --- | --- |
| Application | `1.4.0` |
| Schema | `3` |
| Agent Skill | `plan-list 3.8.3` |
| Python | `3.12+` |
| 平台 | Windows 10/11 |
| 发布日期 | 2026-12-26 |

发布文件：

- [PlanList-1.4.0-skill-3.8.3.zip](PlanList-1.4.0-skill-3.8.3.zip)
- [SHA-256 sidecar](PlanList-1.4.0-skill-3.8.3.zip.sha256)
- [包内逐文件校验表](PlanList-1.4.0-skill-3.8.3/SHA256SUMS.txt)

## 本次更新

- **正式阶段封口**：默认审计导出原子封存活动 Stage 与全部活跃 Topic，生成不可变快照并默认
  创建下一 Stage；`--topic-ref` / `--space-ref` 仅用于显式只读预览。
- **主题级焦点定位**：每个 Topic 独立维护 C 焦点，支持多主题并行时按主题定位当前条目。
- **结构化流程图**：Entry 的 `agent.diagram` 扩展由只读 HTML 渲染为安全 SVG，不执行扩展中
  的 HTML 或脚本。
- **更清晰的只读预览**：C/G/P 分区配色、P/A/T 状态标签、活跃/已封存主题分区、可拖动栏宽、
  一键展开收起与正文自动换行。
- **计划步骤软上限**：Skill 指导同一层直接待推进步骤收敛到 4～5 个，同时保留递归展开能力；
  该限制属于工作指导，不是 API 硬限制。

![结构化 agent.diagram 扩展渲染为安全 SVG 流程图](PlanList-1.4.0-skill-3.8.3/docs/assets/planlist-diagram.png)

## 快速开始

解压 ZIP 后双击：

```text
PlanList-1.4.0-skill-3.8.3\PlanList\打开PlanList.cmd
```

输入已有工程路径。PlanList 会在该工程内初始化标准 `.planlist/`，启动本地 API，并打开只读
HTML 预览。也可以直接运行：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

关闭预览网页后，本次服务自动退出。安装、Python 选择、数据目录和故障排查见
[INSTALL.md](PlanList-1.4.0-skill-3.8.3/INSTALL.md)。

## Skill 基本使用方法（仅针对 PlanList）

> 适用范围仅限 PlanList 这一结构化短期记忆组件，不泛化为对其他组件或所有任务的效果保证。

1. **准备初始步骤。** 从项目文档、需求说明中提取设计步骤，或者直接带入自己初步设想的目标、
   方案与拆解；不必一次写全，先把当前理解交给 AI。
2. **与 AI 讨论并优化步骤。** 让 Agent 结合文档和当前工程，与用户一起补齐目标、边界、依赖、
   风险与验收标准；通过 `$plan-list` 把收敛后的阶段与步骤写入 PlanList 的 P/Sx，把关键
   取舍与约束写入 A，把验证写入 T，把现状与焦点写入 C。当前层保持 4～5 个直接待推进
   步骤，需要时再用嵌套 task、argument 和 test 展开细节。
3. **高级 Agent 监督，低级 Agent 执行反馈。** 在支持 Agent 编排的环境中，高级 Agent 依据
   PlanList 的目标、焦点与状态分派低级执行 Agent；执行 Agent 完成实现或测试后，把结果与
   证据写回对应的 Sx/Ax/Tx/C，高级 Agent 核对前置依赖、锁定决策、约束和证据，处理偏差并
   推进下一步，形成监督、执行、反馈的闭环。
4. **阶段边界收口。** 关键节点核对实现结果与计划声明是否一致；用户确认阶段完成后，执行
   结构检查并导出正式阶段审计包。默认正式导出会封存 Stage 与活跃 Topic，并切换到下一
   Stage。

> PlanList 本身不内置 Agent 调度器；自动派发与多角色协同取决于调用它的宿主 Agent 是否支持
> 子 Agent 或角色协作。PlanList 提供同一份结构化账本、HTTP API 与 Skill 约束，使高级与
> 低级 Agent 始终对齐。若宿主不支持自动编排，可由用户手动切换 Agent，流程不变。

先根据文档或自己的想法与 AI 讨论出长程 PLAN，再由高级 Agent 监督低级 Agent 执行、反馈和
审查，可以让计划和实现围绕同一份可查询的短期记忆协同，避免上下文压缩后失焦，在复杂长程
任务中大大提升实现效果。

## 核心能力

- `C` 当前状态：事实、范围、阻塞和当前焦点硬链接。
- `G` Topic 总控：全局原则、跨任务论证和验证。
- `P` 推进进度：支持任意深度的 task 递归。
- `argument`：论证、锁定决策、约束和被拒方案保存在同一条目。
- `test`：预期、实际和证据保存在同一条目。
- P/A/T 状态：`open`、`active`、`blocked`、`done`。
- 稳定身份：`id`、`key` 和 `ENT:` ref；显示编号由后端派生。
- 完整提取：JSONL 快照、阶段封口、审计包、逐项核查表和哈希验证。

```text
Topic
├─ C  当前状态
├─ G  Topic 总控
└─ P  推进进度
   └─ task -> task | argument | test
              argument -> test
              test     -> test
```

## 当前焦点

焦点由 Topic 的 C Section 保存为 Entry 硬链接，不复制目标正文，可指向同一 Topic 的任意
`task / argument / test`。多个主题并行时各自保留独立焦点，HTML 在每个主题行提供定位入口。

## 发布包内容

```text
PlanList-1.4.0-skill-3.8.3/
├─ README.md
├─ INSTALL.md
├─ VERSION.json
├─ SHA256SUMS.txt
├─ LICENSE
├─ docs/assets/
├─ PlanList/
│  ├─ README.md
│  ├─ INSTALL.md
│  ├─ VERSION.json
│  ├─ docs/assets/
│  ├─ backend/plan_list/
│  ├─ frontend/
│  ├─ schemas/
│  ├─ open-planlist.ps1
│  └─ 打开PlanList.cmd
└─ skill/plan-list/
```

`PlanList/` 是可独立运行的模块目录；`skill/plan-list/` 是与当前 API 同步的 Agent Skill。

## 校验

直接核对下载文件：

```powershell
Get-Content '.\PlanList-1.4.0-skill-3.8.3.zip.sha256'
Get-FileHash '.\PlanList-1.4.0-skill-3.8.3.zip' -Algorithm SHA256
```

当前 ZIP SHA-256：

```text
7c028dc334b02954d9afa85415611862ab0b2679f45f9bd69cec3f7927b1adde
```

解压后可按 `SHA256SUMS.txt` 校验全部 50 个受校验文件。发布验证包括：

- Skill Creator 校验通过。
- ZIP sidecar 和包内 50 个文件 SHA-256 全部匹配。
- 解包后 `Windows PowerShell 5.1` 启动器可正常运行。
- API `1.4.0`、schema `3`、SQLite integrity `ok`、`structure.ok=true`。
- HTML、样式和脚本均返回 `200`。
- 发布内容不包含 tests、Python 缓存、`.runtime`、私有 `.planlist` 或开发期草稿。

## 发布记录

| 版本 | Skill | Schema | 日期 | 说明 |
| --- | --- | --- | --- | --- |
| [`1.4.0`](PlanList-1.4.0-skill-3.8.3/README.md) | `3.8.3` | `3` | 2026-12-26 | 阶段封口、主题级焦点、`agent.diagram`、分区配色与预览优化 |
