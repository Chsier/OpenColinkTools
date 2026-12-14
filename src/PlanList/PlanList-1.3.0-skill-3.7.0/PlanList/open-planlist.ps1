[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Workspace = "",

    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "PlanList 本地预览"

$backendRoot = Join-Path $PSScriptRoot "backend"

function Resolve-Workspace {
    param([string]$Requested)

    if ($Requested) {
        return (Resolve-Path -LiteralPath $Requested).Path
    }

    if ($env:PLANLIST_WORKSPACE) {
        return (Resolve-Path -LiteralPath $env:PLANLIST_WORKSPACE).Path
    }

    $candidate = (Get-Location).Path
    while ($candidate) {
        if (Test-Path -LiteralPath (Join-Path $candidate ".planlist") -PathType Container) {
            return $candidate
        }
        $parent = Split-Path -Path $candidate -Parent
        if (-not $parent -or $parent -eq $candidate) {
            break
        }
        $candidate = $parent
    }

    $entered = (Read-Host "请输入 PlanList 工程目录").Trim().Trim('"')
    if (-not $entered) {
        throw "未提供 PlanList 工程目录。"
    }
    return (Resolve-Path -LiteralPath $entered).Path
}

function Resolve-Python {
    param([string]$WorkspacePath)

    if ($env:PLANLIST_PYTHON) {
        return (Resolve-Path -LiteralPath $env:PLANLIST_PYTHON).Path
    }

    $candidates = @(
        (Join-Path $WorkspacePath ".venv\Scripts\python.exe"),
        (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
        (Join-Path (Split-Path $PSScriptRoot -Parent) ".venv\Scripts\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }

    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        return $pythonCommand.Source
    }

    throw "未找到 Python。请设置 PLANLIST_PYTHON 或安装 Python 3.12+。"
}

$workspacePath = Resolve-Workspace -Requested $Workspace
if (-not $workspacePath -or -not (Test-Path -LiteralPath $workspacePath -PathType Container)) {
    throw "工程目录不存在：$workspacePath"
}

$python = Resolve-Python -WorkspacePath $workspacePath
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = $backendRoot
$arguments = @(
    "-B",
    "-m",
    "plan_list",
    "serve",
    "--workspace",
    $workspacePath,
    "--port",
    "0",
    "--fallback-workspace",
    (Join-Path $PSScriptRoot ".runtime\launcher-workspace"),
    "--exit-after-browser"
)
if (-not $NoBrowser) {
    $arguments += "--open"
}

Write-Host "PlanList 工程：$workspacePath"
Write-Host "关闭预览网页后，此窗口会自动退出；按 Ctrl+C 可手动停止。"
& $python @arguments
$exitCode = $LASTEXITCODE
if ($exitCode -ne 0) {
    Write-Host ""
    Write-Host "PlanList 启动失败，退出码：$exitCode" -ForegroundColor Red
    exit $exitCode
}
