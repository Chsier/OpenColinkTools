<p align="center">
  <img src="PlanList-1.3.0-skill-3.7.0/docs/assets/planlist-mark.svg" width="76" height="76" alt="PlanList">
</p>

<h1 align="center">PlanList Releases</h1>

<p align="center">
  <strong>面向 Agent 的本地结构化短期记忆。</strong><br>
  以经过 Schema 校验的 C/G/P 计划树，替代容易污染和失真的 Markdown 上下文。
</p>

<p align="center">
  <img src="PlanList-1.3.0-skill-3.7.0/docs/assets/badge-version.svg" alt="PlanList 1.3.0">
  <img src="PlanList-1.3.0-skill-3.7.0/docs/assets/badge-schema.svg" alt="schema 3">
  <img src="PlanList-1.3.0-skill-3.7.0/docs/assets/badge-skill.svg" alt="plan-list skill 3.7.0">
  <img src="PlanList-1.3.0-skill-3.7.0/docs/assets/badge-python.svg" alt="Python 3.12+">
</p>

<p align="center">
  <a href="PlanList-1.3.0-skill-3.7.0.zip"><strong>下载最新发布包</strong></a> ·
  <a href="PlanList-1.3.0-skill-3.7.0/PlanList/README.md">模块文档</a> ·
  <a href="PlanList-1.3.0-skill-3.7.0/INSTALL.md">安装说明</a> ·
  <a href="PlanList-1.3.0-skill-3.7.0/PlanList/schemas/api.openapi.yaml">OpenAPI</a>
</p>

![PlanList 只读预览：递归计划树、执行状态、当前焦点和结构化决策数据](PlanList-1.3.0-skill-3.7.0/docs/assets/planlist-overview.png)

PlanList 将正在执行的目标、ARGUE 结论、测试证据和当前焦点保存为可查询的结构化 Entry。
人类只阅读本地 HTML；Agent 通过严格 HTTP API 写入。它适合长线开发、上下文压缩和阶段交接，
不依赖模型自行维护自由格式计划。

## 最新版本

| 项目 | 当前值 |
| --- | --- |
| Application | `1.3.0` |
| Schema | `3` |
| Agent Skill | `plan-list 3.7.0` |
| Python | `3.12+` |
| 平台 | Windows 10/11 |
| 发布日期 | 2026-12-14 |

发布文件：

- [PlanList-1.3.0-skill-3.7.0.zip](PlanList-1.3.0-skill-3.7.0.zip)
- [SHA-256 sidecar](PlanList-1.3.0-skill-3.7.0.zip.sha256)
- [包内逐文件校验表](PlanList-1.3.0-skill-3.7.0/SHA256SUMS.txt)

## 快速开始

解压 ZIP 后双击：

```text
PlanList-1.3.0-skill-3.7.0\PlanList\打开PlanList.cmd
```

输入已有工程路径。PlanList 会在该工程内初始化标准 `.planlist/`，启动本地 API，并打开只读
HTML 预览。也可以直接运行：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

关闭预览网页后，本次服务自动退出。安装、Python 选择、数据目录和故障排查见
[INSTALL.md](PlanList-1.3.0-skill-3.7.0/INSTALL.md)。

## 核心能力

- `C` 当前状态：事实、范围、阻塞和唯一焦点硬链接。
- `G` Topic 总控：全局原则、跨任务论证和验证。
- `P` 推进进度：支持任意深度 task 递归。
- `argument`：论证、锁定决策、约束和被拒方案保存在同一条目。
- `test`：预期、实际和证据保存在同一条目。
- P/A/T 状态：`open`、`active`、`blocked`、`done`。
- 稳定身份：`id`、`key` 和 `ENT:` ref；显示编号由后端派生。
- 完整提取：JSONL 快照、审计包、逐项核查表和哈希验证。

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
`task / argument / test`。

![C 区当前焦点与只读详情](PlanList-1.3.0-skill-3.7.0/docs/assets/planlist-current-state.png)

## 发布包内容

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
│  ├─ backend/plan_list/
│  ├─ frontend/
│  ├─ schemas/
│  ├─ open-planlist.ps1
│  └─ 打开PlanList.cmd
└─ skill/plan-list/
```

`PlanList/` 是可独立阅读的模块目录；`skill/plan-list/` 是与当前 API 同步的 Agent Skill。

## 校验

直接核对下载文件：

```powershell
Get-Content '.\PlanList-1.3.0-skill-3.7.0.zip.sha256'
Get-FileHash '.\PlanList-1.3.0-skill-3.7.0.zip' -Algorithm SHA256
```

当前 ZIP SHA-256：

```text
7fc9aa4e4bc9f5ae010511b7a1954c6e45a9ce4efb3e5630ad1e8dde69a8f01b
```

解压后可按 `SHA256SUMS.txt` 校验包内文件。发布验证包括：

- Skill Creator 校验通过。
- 包内 49 个文件 SHA-256 全部匹配。
- 解包后 API `1.3.0`、schema `3`、SQLite integrity `ok`。
- 结构检查 `structure.ok=true`，HTML 返回 `200`。
- 发布内容不包含 tests、Python 缓存、`.runtime` 或私有 `.planlist`。

## 发布记录

| 版本 | Skill | Schema | 日期 | 说明 |
| --- | --- | --- | --- | --- |
| [`1.3.0`](PlanList-1.3.0-skill-3.7.0/README.md) | `3.7.0` | `3` | 2026-12-14 | 完整 API、焦点、状态、审计导出与 GitHub 发布文档 |
