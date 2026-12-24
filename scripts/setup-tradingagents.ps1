$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$source = Join-Path $projectRoot "TradingAgents"
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$cache = Join-Path $projectRoot "data\pip-cache"
$temp = Join-Path $projectRoot "data\setup-temp"

if (-not (Test-Path -LiteralPath $python)) {
    throw "请先完成主项目 Python 环境安装。"
}

New-Item -ItemType Directory -Force -Path $cache, $temp | Out-Null
$env:PIP_CACHE_DIR = $cache
$env:TEMP = $temp
$env:TMP = $temp

if (-not (Test-Path -LiteralPath (Join-Path $source ".git"))) {
    git clone https://github.com/TauricResearch/TradingAgents.git $source
}

git -C $source fetch --tags
git -C $source checkout be952b8eccb49720509af544c6675233bc1f10d0

$aiPython = Join-Path $source ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $aiPython)) {
    & $python -m venv (Join-Path $source ".venv")
}

& $aiPython -m pip install --upgrade pip
& $aiPython -m pip install -e $source

$local = Join-Path $source ".local"
New-Item -ItemType Directory -Force -Path $local | Out-Null
Copy-Item -LiteralPath (Join-Path $projectRoot "integrations\tradingagents\run_tradingagents.py") -Destination $local -Force
Copy-Item -LiteralPath (Join-Path $projectRoot "integrations\tradingagents\sol_analysis.py") -Destination $local -Force

$envFile = Join-Path $source ".env"
if (-not (Test-Path -LiteralPath $envFile)) {
    Copy-Item -LiteralPath (Join-Path $source ".env.example") -Destination $envFile
}

Write-Host "TradingAgents 已安装到项目内的 G/当前磁盘目录。"
Write-Host "请编辑 $envFile，只填写你实际使用的模型供应商密钥和模型配置。"
