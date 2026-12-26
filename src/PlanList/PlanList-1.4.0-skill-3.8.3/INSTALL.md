# PlanList 安装与运行

## 环境要求

- Windows 10/11
- PowerShell 5.1 或更新版本
- Python 3.12+
- 可选的工程内 `.venv`

发布包不捆绑 Python 或第三方运行库。后端、启动器和 Skill 脚本只使用 Python 标准库。

## 启动现有工程

双击：

```text
PlanList\打开PlanList.cmd
```

输入工程绝对路径。启动器会：

1. 优先使用工程或发布包中的 `.venv\Scripts\python.exe`。
2. 没有找到虚拟环境时回退到系统 `python`。
3. 在工程下初始化标准 `.planlist/`。
4. 打开只读 HTML 预览。
5. 页面关闭后退出本次启动的服务。

也可以直接运行：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

指定 Python：

```powershell
$env:PLANLIST_PYTHON = 'D:\Projects\Demo\.venv\Scripts\python.exe'
.\PlanList\open-planlist.ps1 -Workspace 'D:\Projects\Demo'
```

如果已经存在 `.planlist`，启动器会直接打开该工程，不覆盖已有数据。

## 直接运行 API

纯 Agent 或无人值守场景不使用浏览器心跳：

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '.\PlanList\backend').Path
python -B -m plan_list serve `
  --workspace 'D:\Projects\Demo' `
  --host 127.0.0.1 `
  --port 8766
```

验证：

```powershell
Invoke-RestMethod 'http://127.0.0.1:8766/api/v1/health'
Invoke-RestMethod 'http://127.0.0.1:8766/api/v1/workspace'
Invoke-RestMethod 'http://127.0.0.1:8766/api/v1/workspace/check'
```

必须核对 `workspace_path` 等于当前工程，且 `schema_version` 为 `3`。

## 安装 Agent Skill

```powershell
$target = Join-Path $env:USERPROFILE '.codex\skills\plan-list'
Copy-Item -Recurse -Force '.\skill\plan-list' $target
```

安装后新会话使用 `$plan-list`。Skill 会探测当前工程的 PlanList runtime，不扫描其他工程。

## 校验发布包

ZIP sidecar：

```powershell
Get-Content '.\PlanList-1.4.0-skill-3.8.3.zip.sha256'
Get-FileHash '.\PlanList-1.4.0-skill-3.8.3.zip' -Algorithm SHA256
```

两个 SHA-256 必须一致。解压后还可以在包根目录按 `SHA256SUMS.txt` 校验全部文件：

```powershell
Get-Content '.\SHA256SUMS.txt' | ForEach-Object {
  $expected, $relative = $_ -split '\s+', 2
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $relative).Hash.ToLower()
  if ($actual -ne $expected) { throw "Mismatch: $relative" }
}
```

## 数据位置

```text
<workspace>/
└─ .planlist/
   ├─ planlist.sqlite3
   ├─ planlist.sqlite3-wal
   ├─ planlist.sqlite3-shm
   ├─ workspace.json
   ├─ backups/
   └─ exports/
```

不要手工编辑或替换正在使用的 SQLite 文件。备份、恢复、归档、阶段封口和提取都通过
HTTP API。

## Git 行为

首次使用真实工程启动时，PlanList 可能在外层 Git `.git/info/exclude` 中最小追加：

```text
/.planlist/
```

它不会把 `.planlist` 加入 tracked `.gitignore`，也不会提交计划数据。受控自动化测试可在
本次进程中设置：

```powershell
$env:PLANLIST_SKIP_OUTER_EXCLUDE = '1'
```

## 故障排查

- `workspace.planlist_missing`：目标工程尚未初始化；重新通过启动器打开。
- `database.schema_unsupported`：停止使用旧数据库，在新工作区重建当前 schema 3 数据。
- `entry.revision_conflict`：重新读取 revision，不覆盖重试。
- `request.unknown_field`：删除未声明字段，按当前 OpenAPI 修改。
- `stage.selection_required`：存在多个活动 Stage；由用户选择后显式传入 `--stage-ref`。
- 无法找到 runtime：设置 `PLANLIST_HOME` 或使用本包启动器，不要查找其他工程的服务。

完整错误和恢复说明见 `skill/plan-list/references/failure-recovery.md`。
