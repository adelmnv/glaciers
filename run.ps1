# GlacierWatch Хоргос — запуск веб-платформы одной командой:
#   powershell -ExecutionPolicy Bypass -File run.ps1
# Открыть: http://127.0.0.1:8000
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = "C:\glaciers_data\venv\Scripts\python.exe"
if (-not (Test-Path "$root\frontend\dist\index.html")) {
    Write-Host "Сборка фронтенда..."
    Push-Location "$root\frontend"
    if (-not (Test-Path node_modules)) { npm install }
    npm run build
    Pop-Location
}
Push-Location "$root\backend"
Write-Host "GlacierWatch: http://127.0.0.1:8000"
& $py -m uvicorn app:app --host 127.0.0.1 --port 8000
Pop-Location
