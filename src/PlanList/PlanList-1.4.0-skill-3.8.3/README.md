<p align="center">
  <img src="docs/assets/planlist-mark.svg" width="72" height="72" alt="PlanList">
</p>

<h1 align="center">PlanList</h1>

<p align="center">
  <strong>面向 Agent 的本地结构化短期记忆。</strong><br>
  用可验证的 C/G/P 计划树，替代容易污染和失真的 Markdown 上下文。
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
  <a href="PlanList/schemas/api.openapi.yaml">OpenAPI</a> ·
  <a href="skill/plan-list/SKILL.md">Agent Skill</a>
</p>

![PlanList 只读预览：递归计划树、执行状态、当前焦点和结构化决策数据](docs/assets/planlist-overview.png)

PlanList 把“当前在做什么、为什么这样做、还要做什么、验证到了什么程度”保存为可查询的
结构化条目。人类只阅读本地 HTML；Agent 通过严格 HTTP API 写入。计划不会散落在聊天记录
和多份 Markdown 中，也不依赖某个模型自行记住全部上下文。

## 快速开始

### 1. 准备环境

- Windows 10/11。
- Python 3.12 或更新版本。
- 一个已有工程目录，例如 `D:\Projects\Demo`。

### 2. 启动

双击：

```text
PlanList\打开PlanList.cmd
```

输入工程目录后，PlanList 会在其中创建标准 `.planlist` 数据目录，并自动打开只读预览。
也可以在 PowerShell 中直接指定工程：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

如工程已有 `.venv`，启动器会优先复用它；也可以通过环境变量指定解释器：

```powershell
$env:PLANLIST_PYTHON = 'D:\Projects\Demo\.venv\Scripts\python.exe'
.\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

默认 API 地址由启动器动态选择，并显示在控制台中。关闭预览网页后，本次启动的服务按
500 ms 心跳与 1.5 s 超时自动退出。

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

## 它解决什么问题

| 长线开发中的问题 | PlanList 的处理方式 |
| --- | --- |
| 上下文压缩后忘记当前目标 | C 区保存当前事实、范围、阻塞；焦点硬链接指向正在处理的 P/A/T |
| 计划越写越乱，难以精确提取 | 条目由 schema 校验并通过 API 写入，不再依赖自由格式 Markdown |
| 不同方向互相污染 | Space 隔离完全无关的工作，Topic 隔离同一方向内的设计点 |
| 临时发散破坏主线 | P 支持 task 递归，ARGUE 和 TEST 以结构化子条目绑定父任务 |
| 不知道哪些工作已完成 | task / argument / test 统一显示 `open / active / blocked / done` |
| 下游无法可靠消费阶段结果 | 提供完整 JSONL 提取、阶段封口、审计包、逐项核查表和哈希验证 |

## 核心模型

```text
Workspace
└─ Space
   └─ Topic
      ├─ C  当前状态
      │  └─ current-state note + focus 硬链接
      ├─ G  Topic 总控
      │  └─ task -> task | argument | test
      └─ P  推进进度
         └─ task -> task | argument | test
                    argument -> test
                    test     -> test
```

所有 Entry 使用稳定身份，例如：

```text
SPC:demo-engineering
TOP:demo-engineering.delivery-readiness
ENT:demo-engineering.delivery-readiness.P.integration-hardening
ENT:demo-engineering.delivery-readiness.P.retry-window-argument
```

显示编号由后端派生，重排后可以变化：

```text
G1
S1
S1.1
S1.2.A1
S1.2.A1.T1
```

因此自动化引用始终使用 `id`、`key` 或 `ref`，不把 `S1.2.A1` 当作永久身份。

## 当前焦点

Topic 的 C Section 保存一个可空的焦点 `entry_id`，可以指向同一 Topic 的任意
`task / argument / test`。每个 Topic 独立维护自己的焦点，多主题并行时不会串线。焦点不
复制目标内容；HTML 实时读取目标标题、编号、类型和状态，并支持“定位焦点”跳转。

![C 区当前焦点的硬链接与只读详情](docs/assets/planlist-overview.png)

这让“计划有多个 active 条目”和“用户此刻真正处理哪一个条目”成为两个独立概念，适合频繁
切换设计点，又不会让 C 区变成第二份计划树。

## 可视化预览

- 活跃空间、归档空间分区显示，默认展开状态清晰可见。
- Topic 固定显示 C/G/P 三区，并使用不同分区颜色和加粗标签。
- P/A/T 标签直接显示四种执行状态；父项不自动传播完成状态。
- 活跃主题与已封存主题分区，已封存主题默认折叠且只读。
- 支持一键全部展开/收起、展开分区、可拖动栏宽和正文自动换行。
- `agent.diagram` 扩展可由只读页面直接渲染为安全 SVG，不执行 HTML 或脚本。

![结构化 agent.diagram 扩展渲染为安全 SVG 流程图](docs/assets/planlist-diagram.png)

## Agent 工作循环

1. Agent 先核对 `/workspace`，确认当前 API 属于当前工程。
2. 在 P 中建立或调整 Sx，写入目标、方案、完成标准和下一步；同一层直接待推进步骤建议收敛到
   4～5 个，避免一次平铺过多未来节点。
3. 需要讨论时，在目标 Sx 下建立 Ax；论点、决策、约束和被拒方案保存在同一条 argument。
4. 在 Sx 或 Ax 下建立 Tx，记录预期、实际和证据。
5. 切换工作对象时更新该 Topic 的 C 焦点；用户确认完成后才把 Sx 设为 `done`。
6. 需要离开当前任务时通过归档、硬删除、提取或备份 API 显式处理。

计划可以随时改线。新增未来路径使用更深层 task；无关方向使用新 Space；同一方向的新设计点
使用新 Topic；平行实验从明确 revision fork Space。

## HTTP API

PlanList 只暴露一套运行时协议：

```text
http://127.0.0.1:<port>/api/v1
```

最小写请求示例：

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

所有写请求要求唯一 `request_id`。并发敏感写入应携带 `expected_revision`；冲突后必须重新
读取，不允许覆盖重试。请求对象和查询参数都严格拒绝未知字段。

结构化扩展使用 `agent.<namespace>`，例如为某条任务固化为可渲染的流程图：

```json
{
  "request_id": "entry:diagram:retry-flow",
  "schema_version": 1,
  "payload": {
    "title": "请求校验与重试链路",
    "description": "从请求进入到明确返回结果的可审计主路径。",
    "nodes": [
      {"id": "request", "title": "请求到达", "column": 0, "row": 0, "tone": "input"},
      {"id": "guard", "title": "契约与权限校验", "column": 1, "row": 0, "tone": "process"},
      {"id": "retry", "title": "剩余重试预算？", "column": 2, "row": 0, "tone": "decision"},
      {"id": "backoff", "title": "有界指数退避", "column": 2, "row": 1, "tone": "warning"},
      {"id": "result", "title": "返回结果", "column": 3, "row": 0, "tone": "output"}
    ],
    "edges": [
      {"from": "request", "to": "guard", "label": "进入"},
      {"from": "guard", "to": "retry", "label": "校验通过"},
      {"from": "retry", "to": "backoff", "label": "可重试", "style": "dashed"},
      {"from": "backoff", "to": "guard", "label": "下一次请求"},
      {"from": "retry", "to": "result", "label": "终止"}
    ]
  }
}
```

完整契约：

- [OpenAPI 3](PlanList/schemas/api.openapi.yaml)
- [JSON Schema](PlanList/schemas/planlist.schema.json)
- [Agent API 手册](skill/plan-list/references/api.md)

## Agent Skill

发布包携带与当前 API 同步的 `plan-list 3.8.3`：

```text
skill/plan-list/
├─ SKILL.md
├─ agents/openai.yaml
├─ references/
│  ├─ api.md
│  ├─ data-model.md
│  ├─ workflow.md
│  ├─ audit-export.md
│  └─ failure-recovery.md
└─ scripts/
   ├─ runtime_probe.py
   ├─ export_audit_bundle.py
   └─ verify_audit_bundle.py
```

安装到 Codex：

```powershell
Copy-Item -Recurse -Force `
  '.\skill\plan-list' `
  "$env:USERPROFILE\.codex\skills\plan-list"
```

Skill 只操作当前会话工程，不扫描或猜测其他 `.planlist`。API 离线时只检查当前工程的明确
runtime 配置；身份有疑点时停止。

## 提取、阶段封口与审计包

普通快照：

```text
POST /api/v1/spaces/{space_id}/extract
```

正式阶段审计包：

```powershell
python .\skill\plan-list\scripts\export_audit_bundle.py `
  --workspace 'D:\Projects\Demo' `
  --api-url 'http://127.0.0.1:8766/api/v1' `
  --output 'D:\Projects\Demo\output\planlist-audit'
```

将 `--api-url` 替换为启动器显示的实际地址。默认模式是正式阶段封口：

1. 原子封存当前活动 Stage 与全部活跃 Topic，生成只包含本阶段 Topic 的不可变快照。
2. 默认创建并切换到下一 Stage，旧主题进入只读已封存区。
3. 生成 `PSC:` 阶段审计包并校验闭包、覆盖和哈希。

阶段中途只读预览必须显式选择 `--topic-ref TOP:<space>.<topic>` 或
`--space-ref SPC:<space>`；预览不封存任何对象。

审计包包含：

```text
manifest.json
resource-index.jsonl
audit-items.jsonl
review-sheet.jsonl
source-extraction.zip
```

资源、逐项审计和核查表由脚本生成并互相校验。下游实例只需填写核查结果，不需要自行猜测
有哪些计划条目被遗漏。完成后可离线复核：

```powershell
python .\skill\plan-list\scripts\verify_audit_bundle.py `
  --bundle 'D:\Projects\Demo\output\planlist-audit\planlist-stage-audit-...' `
  --workspace 'D:\Projects\Demo' `
  --require-review-complete
```

## 数据与安全边界

- `.planlist/planlist.sqlite3` 是本地短期记忆账本。
- 默认不把 `.planlist` 提交到外层 Git；启动器只最小维护外层 `.git/info/exclude`。
- Agent 不直接读写 SQLite、WAL、备份或导出文件。
- 软归档可恢复；Entry 硬删除不可恢复，由用户明确决定。
- 备份和恢复只在用户要求时执行，恢复必须显式确认。
- PlanList 不自动压缩、不自动删除归档、不自动写入其他长期资源。
- 只读 HTML 不提供写按钮，也不暴露内部导出下载。

## 发布包结构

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

发布包不包含 tests、`.runtime`、Python 缓存、私有 `.planlist` 或开发期草稿。

## 验证

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '.\PlanList\backend').Path
python -B -m plan_list serve --workspace 'D:\Projects\Demo' --port 0
```

连接后依次检查：

```text
GET /api/v1/health
GET /api/v1/workspace
GET /api/v1/workspace/check
```

预期：

```text
application_version: 1.4.0
schema_version: 3
integrity: ok
structure.ok: true
```

## 当前版本

- Application `1.4.0`
- Schema `3`
- Skill `plan-list 3.8.3`
- Windows 启动器
- Python `3.12+`

版本说明：

- `1.4.0`：正式审计导出升级为阶段封口；新增主题级焦点定位、`agent.diagram` 安全 SVG
  渲染、分区配色与更完整的只读预览体验；Skill 增加计划步骤软上限指导。

旧 schema、旧 `.A.` ref、旧 Markdown 计划导入器和兼容迁移链不在本版本支持范围内。
旧 schema 数据库返回 `database.schema_unsupported`，不会原地迁移。
