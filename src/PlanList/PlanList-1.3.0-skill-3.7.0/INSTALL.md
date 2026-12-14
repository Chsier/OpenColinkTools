# PlanList 1.3.0 + plan-list 3.7.0

## 环境要求

- Windows 10/11
- Python 3.12 或更高版本
- Microsoft Edge 或 Chrome
- Codex Skill 目录：`%USERPROFILE%\.codex\skills`

PlanList 后端只使用 Python 标准库，不需要安装 Python 包。

## 首次安装

1. 将压缩包解压到固定目录，例如：

   ```text
   C:\Tools\PlanList
   ```

2. 解压后确认存在：

   ```text
   PlanList\打开PlanList.cmd
   skill\plan-list\SKILL.md
   ```

3. 设置用户环境变量 `PLANLIST_HOME`：

   ```powershell
   [Environment]::SetEnvironmentVariable(
     "PLANLIST_HOME",
     "C:\Tools\PlanList\PlanList",
     "User"
   )
   ```

4. 安装 Agent Skill：

   ```powershell
   $dest = Join-Path $env:USERPROFILE ".codex\skills\plan-list"
   if (Test-Path -LiteralPath $dest) {
     throw "目标 Skill 已存在，请先备份或移除：$dest"
   }
   Copy-Item -Recurse -LiteralPath ".\skill\plan-list" -Destination $dest
   ```

5. 重新打开 Codex 会话，使 `plan-list` Skill 和 `PLANLIST_HOME` 生效。

## 启动

双击：

```text
PlanList\打开PlanList.cmd
```

也可以在命令行指定工程：

```powershell
.\PlanList\打开PlanList.cmd "D:\Work\ExampleProject"
```

启动器按以下顺序查找工程：

1. 命令行目录参数。
2. `PLANLIST_WORKSPACE`。
3. 从当前目录向上查找已有 `.planlist`。
4. 交互式输入工程目录。

如果目标工程还没有 `.planlist`，PlanList 会建立全新 schema 3 账本；页面内也可以使用
“新建 PlanList 工程…”选择其他工程目录。

## 数据位置

- 每个工程的短期记忆位于该工程的 `.planlist/`。
- 备份位于 `.planlist/backups/`。
- 提取文件位于 `.planlist/exports/`。
- PlanList 自身的近期工程列表位于安装目录的 `.runtime/`。

`.planlist` 属于工程本地数据，不会进入本发布包。

## 升级

1. 保留各工程的 `.planlist` 目录。
2. 用新版 `PlanList` 目录替换旧运行时。
3. 将新版 `skill\plan-list` 同步到 `%USERPROFILE%\.codex\skills\plan-list`。
4. 保持或更新 `PLANLIST_HOME`，使其指向新版 `PlanList` 目录。

当前 PlanList 只接受 schema 3。旧 schema 数据不会被自动迁移。

## 校验

压缩包与文件 SHA-256 见 `SHA256SUMS.txt`。校验目录内文件：

```powershell
Get-Content SHA256SUMS.txt | ForEach-Object {
  $parts = $_ -split "  ", 2
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $parts[1]).Hash.ToLower()
  if ($actual -ne $parts[0]) { throw "Hash mismatch: $($parts[1])" }
}
```

## 包含内容

```text
PlanList/                 可独立运行的本地预览与 HTTP API
skill/plan-list/          Codex 维护 Skill
INSTALL.md                安装、启动、升级说明
VERSION.json              版本与兼容信息
SHA256SUMS.txt            文件校验清单
```

发布包不包含后端测试、前端测试、`__pycache__`、`.runtime` 或任何用户 `.planlist` 数据。
