[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Workspace = "",

    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "PlanList 本地预览"
$appRoot = $PSScriptRoot
$backendRoot = Join-Path $appRoot "backend"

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

    $selected = (Read-Host "请输入 PlanList 工程目录").Trim()
    if (-not $selected) {
        throw "未指定 PlanList 工程目录。"
    }
    return (Resolve-Path -LiteralPath $selected).Path
}

function Resolve-Python {
    param([string]$WorkspacePath)

    $candidates = @(
        $env:PLANLIST_PYTHON,
        (Join-Path $WorkspacePath ".venv\Scripts\python.exe"),
        (Join-Path $appRoot ".venv\Scripts\python.exe"),
        (Join-Path (Split-Path $appRoot -Parent) ".venv\Scripts\python.exe")
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }

    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        return $pythonCommand.Source
    }
    throw "未找到 Python。请设置 PLANLIST_PYTHON 或安装 Python 3.12。"
}

$workspacePath = Resolve-Workspace -Requested $Workspace
if (-not (Test-Path -LiteralPath $workspacePath -PathType Container)) {
    throw "工程目录不存在：$workspacePath"
}

$python = Resolve-Python -WorkspacePath $workspacePath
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
    (Join-Path $appRoot ".runtime\launcher-workspace"),
    "--exit-after-browser"
)
if (-not $NoBrowser) {
    $arguments += "--open"
}

Write-Host "PlanList 工作区：$workspacePath"
Write-Host "关闭预览网页后，此窗口会自动退出；按 Ctrl+C 可手动停止。"
& $python @arguments
$exitCode = $LASTEXITCODE
if ($exitCode -ne 0) {
    Write-Host ""
    Write-Host "PlanList 启动失败，退出码：$exitCode" -ForegroundColor Red
    exit $exitCode
}
