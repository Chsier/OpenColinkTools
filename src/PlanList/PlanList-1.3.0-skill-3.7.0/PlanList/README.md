<p align="center">
  <img src="docs/assets/planlist-mark.svg" width="64" height="64" alt="PlanList">
</p>

<h1 align="center">PlanList</h1>

<p align="center">
  <strong>面向 Agent 的本地结构化短期记忆。</strong><br>
  用可验证的 C/G/P 计划树替代容易污染的 Markdown 上下文。
</p>

<p align="center">
  <img src="docs/assets/badge-version.svg" alt="version 1.3.0">
  <img src="docs/assets/badge-schema.svg" alt="schema 3">
  <img src="docs/assets/badge-skill.svg" alt="plan-list skill 3.7.0">
  <img src="docs/assets/badge-python.svg" alt="Python 3.12+">
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="INSTALL.md">安装与配置</a> ·
  <a href="schemas/api.openapi.yaml">OpenAPI</a> ·
  <a href="../skill/plan-list/SKILL.md">Agent Skill</a>
</p>

![PlanList 只读预览：递归计划树、执行状态、当前焦点和结构化决策数据](docs/assets/planlist-overview.png)

这个目录是 PlanList 小模块的完整运行单元。人类只阅读模块提供的本地 HTML；Agent 通过
严格 HTTP API 写入结构化计划。模块自带后端、前端、OpenAPI、启动器、版本信息和本说明。

## 快速开始

环境要求：Windows 10/11 和 Python 3.12+。

双击：

```text
打开PlanList.cmd
```

输入已有工程目录后，模块会创建标准 `.planlist` 并打开只读预览。也可以指定目录直接启动：

```powershell
.\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

如需指定解释器：

```powershell
$env:PLANLIST_PYTHON = 'D:\Work\MyProject\.venv\Scripts\python.exe'
.\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

关闭预览网页后，本次服务自动退出。完整配置见 [INSTALL.md](INSTALL.md)。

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

- `C` 保存事实、范围、阻塞和唯一当前焦点。
- `G` 保存 Topic 级原则、全局论证与验证。
- `P` 保存实际推进树，并支持任意深度的 task 递归。
- P/A/T 使用 `open / active / blocked / done` 四种执行状态。
- 稳定身份使用 `id`、`key` 和 `ENT:` ref；`S1.2.A1` 只是可变化的显示编号。

## 当前焦点

当前焦点是 C Section 上的硬链接，只能指向同一 Topic 的 P/A/T。它不复制目标正文，HTML
实时解析目标标题、编号、类型和状态。

![C 区当前焦点的硬链接与只读详情](docs/assets/planlist-current-state.png)

## HTTP API

默认 API 前缀：

```text
http://127.0.0.1:<port>/api/v1
```

最小写入示例：

```json
{
  "request_id": "entry:create:retry-window",
  "expected_revision": 18,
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

## 运行验证

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '.\backend').Path
python -B -m plan_list serve --workspace 'D:\Work\MyProject' --port 0
```

连接后检查：

```text
GET /api/v1/health
GET /api/v1/workspace
GET /api/v1/workspace/check
```

预期 `application_version=1.3.0`、`schema_version=3`、`integrity=ok`、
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
