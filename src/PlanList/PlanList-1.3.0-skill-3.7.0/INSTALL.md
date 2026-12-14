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

1. 寻找工程 `.venv\Scripts\python.exe`。
2. 回退到发布包 `.venv` 或系统 `python`。
3. 在工程下初始化标准 `.planlist/`。
4. 打开只读 HTML 预览。
5. 页面关闭后退出本次服务。

也可以运行：

```powershell
.\PlanList\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

指定 Python：

```powershell
$env:PLANLIST_PYTHON = 'D:\Work\MyProject\.venv\Scripts\python.exe'
.\PlanList\open-planlist.ps1 -Workspace 'D:\Work\MyProject'
```

## 直接运行 API

纯 Agent 或无人值守场景不使用浏览器心跳：

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '.\PlanList\backend').Path
python -B -m plan_list serve `
  --workspace 'D:\Work\MyProject' `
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

安装后新会话使用 `$plan-list`。Skill 会自行探测当前工程的 PlanList runtime，不扫描其他
工程。

## 校验发布包

ZIP sidecar：

```powershell
Get-Content '.\PlanList-1.3.0-skill-3.7.0.zip.sha256'
Get-FileHash '.\PlanList-1.3.0-skill-3.7.0.zip' -Algorithm SHA256
```

两个 SHA-256 必须一致。解压后还可按 `SHA256SUMS.txt` 校验包内文件。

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

不要手工编辑或替换正在使用的 SQLite 文件。备份、恢复、归档和提取都通过 HTTP API。

## Git 行为

首次使用真实工程启动时，PlanList 可能在外层 Git `.git/info/exclude` 中最小追加：

```text
/.planlist/
```

它不会把 `.planlist` 加入 tracked `.gitignore`，也不会提交计划数据。受控自动化测试可使
`PLANLIST_SKIP_OUTER_EXCLUDE=1` 禁止这项持久副作用。

## 故障排查

- `workspace.planlist_missing`：目标工程尚未初始化；重新通过启动器打开。
- `database.schema_unsupported`：停止使用旧数据库，在新工作区重建当前 schema 3 数据。
- `entry.revision_conflict`：重新读取 revision，不覆盖重试。
- `request.unknown_field`：删除未声明字段，按当前 OpenAPI 修改。
- 无法找到 runtime：设置 `PLANLIST_HOME` 或使用本包启动器，不要查找其他工程的服务。

完整错误和恢复说明见 `skill/plan-list/references/failure-recovery.md`。
