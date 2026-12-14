<p align="center">
  <img src="docs/assets/planlist-mark.svg" width="72" height="72" alt="PlanList">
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
  <a href="PlanList/schemas/api.openapi.yaml">OpenAPI</a> ·
  <a href="skill/plan-list/SKILL.md">Agent Skill</a>
</p>

![PlanList 只读预览：递归计划树、执行状态、当前焦点和结构化决策数据](docs/assets/planlist-overview.png)

PlanList 把“当前在做什么、为什么这样做、还要做什么、验证到了什么程度”保存为可查询的
结构化条目。人类只阅读本地 HTML；Agent 通过严格 HTTP API 写入。计划不会散落在聊天记录
和多份 Markdown 中，也不依赖某个模型自行记住上下文。

## 快速开始

### 1. 准备环境

- Windows 10/11。
- Python 3.12 或更新版本。
- 一个已有工程目录，例如 `D:\Work\MyProject`。

### 2. 启动

双击：

```text
PlanList\打开PlanList.cmd
```

输入工程目录后，PlanList 会在其中创建标准 `.planlist` 数据目录，并自动打开只读预览。
也可以在 PowerShell 中直接指定工程：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

如工程已有 `.venv`，启动器会优先复用它；也可以通过环境变量指定解释器：

```powershell
$env:PLANLIST_PYTHON = 'D:\Work\MyProject\.venv\Scripts\python.exe'
.\PlanList\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

默认 API 地址由启动器动态选择，并显示在控制台中。关闭预览网页后，本次启动的服务会自动退出。

## 它解决什么问题

| 长线开发中的问题 | PlanList 的处理方式 |
| --- | --- |
| 上下文压缩后忘记当前目标 | C 区保存当前事实、范围、阻塞；焦点硬链接指向正在处理的 P/A/T |
| 计划越写越乱，难以精确提取 | 条目由 schema 校验并通过 API 写入，不再依赖自由格式 Markdown |
| 不同方向互相污染 | Space 隔离完全无关的工作，Topic 隔离同一方向内的设计点 |
| 临时发散破坏主线 | P 支持 task 递归，ARGUE 和 TEST 以结构化子条目绑定父任务 |
| 不知道哪些工作已完成 | task / argument / test 统一显示 `open / active / blocked / done` |
| 下游无法可靠消费阶段结果 | 提供完整 JSONL 提取、审计包、逐项核查表和哈希验证 |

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
`task / argument / test`。焦点不复制目标内容；HTML 实时读取目标标题、编号、类型和状态。

![C 区当前焦点的硬链接与只读详情](docs/assets/planlist-current-state.png)

这让“计划有多个 active 条目”和“用户此刻真正处理哪一个条目”成为两个独立概念，适合频繁
切换设计点，又不会让 C 区变成第二份计划树。

## Agent 工作循环

1. Agent 先核对 `/workspace`，确认当前 API 属于当前工程。
2. 在 P 中建立或调整 Sx，写入目标、方案、完成标准和下一步。
3. 需要讨论时，在目标 Sx 下建立 Ax；论点、决策、约束和被拒方案保存在同一条 argument。
4. 在 Sx 或 Ax 下建立 Tx，记录预期、实际和证据。
5. 切换工作对象时更新 C 焦点；用户确认完成后才把 Sx 设为 `done`。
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

所有写请求要求唯一 `request_id`。并发敏感写入应携带 `expected_revision`；冲突后必须重新
读取，不允许覆盖重试。请求对象和查询参数都严格拒绝未知字段。

完整契约：

- [OpenAPI 3](PlanList/schemas/api.openapi.yaml)
- [JSON Schema](PlanList/schemas/planlist.schema.json)
- [Agent API 手册](skill/plan-list/references/api.md)

## Agent Skill

发布包携带与当前 API 同步的 `plan-list 3.7.0`：

```text
skill/plan-list/
├─ SKILL.md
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

## 提取与审计包

普通快照：

```text
POST /api/v1/spaces/{space_id}/extract
```

Topic 级完整审计包：

```powershell
python .\skill\plan-list\scripts\export_audit_bundle.py `
  --workspace 'D:\Work\MyProject' `
  --topic-ref 'TOP:demo-engineering.delivery-readiness' `
  --output 'D:\Work\MyProject\output\planlist-audit'
```

审计包包含：

```text
manifest.json
resource-index.jsonl
audit-items.jsonl
review-sheet.jsonl
source-extraction.zip
```

资源、逐项审计和核查表都由脚本生成并互相校验。下游实例只需填写核查结果，不需要自行猜测
有哪些计划条目被遗漏。

## 数据与安全边界

- `.planlist/planlist.sqlite3` 是本地短期记忆账本。
- 默认不把 `.planlist` 提交到外层 Git；启动器只最小维护外层 `.git/info/exclude`。
- Agent 不直接读写 SQLite、WAL、备份或导出文件。
- 软归档可恢复；Entry 硬删除不可恢复，由用户明确决定。
- 备份和恢复只在用户要求时执行，恢复必须显式确认。
- PlanList 不自动压缩、不自动删除归档、不自动写入 Plan Book 或 FSM。

## 发布包结构

```text
PlanList-1.3.0-skill-3.7.0/
├─ README.md
├─ INSTALL.md
├─ VERSION.json
├─ SHA256SUMS.txt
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

## 验证

```powershell
$env:PYTHONPATH = (Resolve-Path '.\PlanList\backend').Path
python -B -m plan_list serve --workspace 'D:\Work\MyProject' --port 0
```

连接后依次检查：

```text
GET /api/v1/health
GET /api/v1/workspace
GET /api/v1/workspace/check
```

预期：

```text
application_version: 1.3.0
schema_version: 3
integrity: ok
structure.ok: true
```

## 当前版本

- Application `1.3.0`
- Schema `3`
- Skill `3.7.0`
- Windows 启动器
- Python `3.12+`

旧 schema、旧 `.A.` ref、PlanMD 导入器和兼容迁移链不在本版本支持范围内。
