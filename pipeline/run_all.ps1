# Полный воспроизводимый конвейер данных и модели (≈ 1.5–3 ч, зависит от скорости интернета)
#   powershell -ExecutionPolicy Bypass -File pipeline\run_all.ps1
# s04b_landsat_reflag.py не нужен при чистом запуске: s04 уже использует уточнённое правило QA.
# Он нужен только чтобы пересчитать флаги сцен, скачанных старой версией s04.
$ErrorActionPreference = "Stop"
$data = if ($env:GLACIERS_DATA) { $env:GLACIERS_DATA } else { "C:\glaciers_data" }
$env:GLACIERS_DATA = $data
$py = if (Test-Path "$data\venv\Scripts\python.exe") { "$data\venv\Scripts\python.exe" } else { "python" }
Push-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)
$env:PYTHONIOENCODING = "utf-8"
foreach ($s in "s01_s2_search", "s02_s2_download", "s03_dem", "s03b_terrain3d", "s04_landsat", "s05_labels", "s06_train", "s07_infer", "s08_lakes", "s09_landsat_series", "s10_web_export") {
    Write-Host "=== $s ==="
    & $py -u "$s.py"
    if ($LASTEXITCODE -ne 0) { throw "Шаг $s завершился с ошибкой" }
}
Copy-Item data_manifest.json "$data\web\data_manifest.json" -Force
Pop-Location
