<p align="center">
  <img src="docs/assets/planlist-mark.svg" width="64" height="64" alt="PlanList">
</p>

<h1 align="center">PlanList</h1>

<p align="center">
  <strong>面向 Agent 的本地结构化短期记忆。</strong><br>
  用可验证的 C/G/P 计划树替代容易污染的 Markdown 上下文。
</p>

<p align="center">
  <img src="docs/assets/badge-version.svg" alt="version 1.4.0">
  <img src="docs/assets/badge-schema.svg" alt="schema 3">
  <img src="docs/assets/badge-skill.svg" alt="plan-list skill 3.8.3">
  <img src="docs/assets/badge-python.svg" alt="Python 3.12+">
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="INSTALL.md">安装与配置</a> ·
  <a href="schemas/api.openapi.yaml">OpenAPI</a> ·
  <a href="../skill/plan-list/SKILL.md">Agent Skill</a>
</p>

![PlanList 只读预览：递归计划树、执行状态、当前焦点和结构化决策数据](docs/assets/planlist-overview.png)

这个目录是 PlanList 小模块的完整运行单元。人类只阅读本地 HTML；Agent 通过严格 HTTP API
写入结构化计划。模块自带后端、前端、OpenAPI、启动器、版本信息和本说明。

## 快速开始

环境要求：Windows 10/11 和 Python 3.12+。

双击：

```text
打开PlanList.cmd
```

输入已有工程目录后，模块会创建标准 `.planlist` 并打开只读预览。也可以指定目录直接启动：

```powershell
.\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

如需指定解释器：

```powershell
$env:PLANLIST_PYTHON = 'D:\Projects\Demo\.venv\Scripts\python.exe'
.\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

关闭预览网页后，本次服务自动退出。完整配置见 [INSTALL.md](INSTALL.md)。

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

## 核心模型

```text
Topic
├─ C  当前状态
├─ G  Topic 总控
└─ P  推进进度
   └─ task -> task | argument | test
              argument -> test
              test     -> test
```

- `C` 保存事实、范围、阻塞和当前焦点。
- `G` 保存 Topic 级原则、全局论证与验证。
- `P` 保存实际推进树，并支持任意深度的 task 递归。
- P/A/T 使用 `open / active / blocked / done` 四种执行状态。
- 稳定身份使用 `id`、`key` 和 `ENT:` ref；`S1.2.A1` 只是可变化的显示编号。

计划步骤建议保持 4～5 个直接待推进项；超过时先用嵌套或分组收敛当前视图。该约束属于
Agent 工作指导，不是 API 限制。

## 当前焦点

每个 Topic 的 C Section 独立保存一个可空焦点硬链接，指向同一 Topic 的任意 P/A/T。
焦点不复制目标正文，HTML 实时解析目标标题、编号、类型和状态，并支持按主题“定位焦点”。

![C 区当前焦点的硬链接与只读详情](docs/assets/planlist-overview.png)

## 流程图扩展

任意 Entry 可以通过 `agent.diagram` 扩展保存结构化流程图。只读页面把有效定义渲染为
安全 SVG，不执行扩展中的 HTML 或脚本；无效定义退回原始扩展 JSON。

![结构化 agent.diagram 扩展渲染为安全 SVG 流程图](docs/assets/planlist-diagram.png)

## HTTP API

默认 API 前缀：

```text
http://127.0.0.1:<port>/api/v1
```

最小写入示例：

```json
{
  "request_id": "entry:create:retry-window",
  "key": "retry-window-argument",
  "section": "P",
  "type": "argument",
  "status": "active",
  "title": "重连窗口与退避策略",
  "parent_id": "entry_integration_hardening",
  "content": {
    "text": "固定窗口更容易构建可审计的终止条件。",
    "data": {
      "arguments": ["有限退避不能突破总窗口。"],
      "decisions": ["总重连窗口固定为 45 秒。"],
      "constraints": ["不得静默吞掉最后一次错误。"]
    }
  }
}
```

每个写请求必须提供唯一 `request_id`。并发敏感写入携带 `expected_revision`；未知字段和未知
查询参数都会被拒绝。

- [OpenAPI 3](schemas/api.openapi.yaml)
- [JSON Schema](schemas/planlist.schema.json)
- [Agent API 手册](../skill/plan-list/references/api.md)

## 提取与阶段封口

默认审计导出执行正式阶段封口：原子封存活动 Stage 与全部活跃 Topic，生成不可变快照，
默认创建下一 Stage，再输出 `PSC:` 审计包。阶段中途只读预览必须显式使用
`--topic-ref` 或 `--space-ref`。

审计包包含 `manifest.json`、`resource-index.jsonl`、`audit-items.jsonl`、
`review-sheet.jsonl` 和 `source-extraction.zip`，可由独立 verifier 复核完整性、闭包与
逐项核查完成门禁。

## 运行验证

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '.\backend').Path
python -B -m plan_list serve --workspace 'D:\Projects\Demo' --port 0
```

连接后检查：

```text
GET /api/v1/health
GET /api/v1/workspace
GET /api/v1/workspace/check
```

预期 `application_version=1.4.0`、`schema_version=3`、`integrity=ok`、
`structure.ok=true`。

## 模块内容

```text
PlanList/
├─ README.md
├─ INSTALL.md
├─ VERSION.json
├─ docs/assets/
├─ backend/plan_list/
├─ frontend/
├─ schemas/
├─ open-planlist.ps1
└─ 打开PlanList.cmd
```

`.planlist/` 是工程本地短期记忆数据，不属于本模块源码，也不会作为发布内容。默认情况下，
它不会提交到外层 Git。
