# GlacierWatch Хоргос — запуск веб-платформы одной командой:
#   powershell -ExecutionPolicy Bypass -File run.ps1
# Открыть: http://127.0.0.1:8000
#
# Где лежат данные (папка web с rasters/, vectors/, glacierwatch.sqlite):
#   1) переменная среды GW_DATA, если задана;
#   2) папка data\web внутри проекта (сюда распаковывается архив из GitHub Release);
#   3) C:\glaciers_data\web (машина автора).
# Python: C:\glaciers_data\venv, если есть, иначе .venv в проекте (создаётся автоматически).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $env:GW_DATA) {
    foreach ($c in "$root\data\web", "C:\glaciers_data\web") {
        if (Test-Path "$c\glacierwatch.sqlite") { $env:GW_DATA = $c; break }
    }
}
if (-not $env:GW_DATA -or -not (Test-Path "$env:GW_DATA\glacierwatch.sqlite")) {
    throw "Не найдены данные. Скачайте glacierwatch_web_data.zip из Releases и распакуйте в $root\data (должно получиться data\web\glacierwatch.sqlite)."
}
Write-Host "Данные: $env:GW_DATA"

$py = "C:\glaciers_data\venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = "$root\.venv\Scripts\python.exe"
    if (-not (Test-Path $py)) {
        Write-Host "Создаю окружение Python (.venv) и ставлю зависимости..."
        & py -3 -m venv "$root\.venv"
        if ($LASTEXITCODE -ne 0) { & python -m venv "$root\.venv" }
        & $py -m pip install --upgrade pip
        & $py -m pip install -r "$root\requirements-web.txt"
        if ($LASTEXITCODE -ne 0) { throw "Не удалось установить зависимости Python" }
    }
}

if (-not (Test-Path "$root\frontend\dist\index.html")) {
    Write-Host "Сборка фронтенда..."
    Push-Location "$root\frontend"
    if (-not (Test-Path node_modules)) { npm ci; if ($LASTEXITCODE -ne 0) { npm install } }
    npm run build
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Сборка фронтенда не удалась" }
    Pop-Location
}

Push-Location "$root\backend"
Write-Host "GlacierWatch: http://127.0.0.1:8000"
& $py -m uvicorn app:app --host 127.0.0.1 --port 8000
Pop-Location
