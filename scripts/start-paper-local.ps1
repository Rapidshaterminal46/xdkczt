$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExecutable = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $pythonExecutable)) {
    throw "Python environment is missing. Install the project dependencies before starting."
}

Set-Location -LiteralPath $projectRoot
& $pythonExecutable -m uvicorn app.main:app `
    --app-dir backend `
    --host 127.0.0.1 `
    --port 8765

