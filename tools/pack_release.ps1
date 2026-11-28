# Упаковка данных для GitHub Release (данные не хранятся в git: ~650 МБ растров).
#   powershell -ExecutionPolicy Bypass -File tools\pack_release.ps1
# Результат: C:\glaciers_data\release\
#   glacierwatch_web_data.zip — всё, что нужно сайту (распаковать в <проект>\data → data\web\...)
#   glacierwatch_raw.zip      — исходные данные для полного конвейера (распаковать в C:\glaciers_data → raw\...)
#   glacierwatch_models.zip   — веса U-Net (необязательно)
$ErrorActionPreference = "Stop"
$data = if ($env:GLACIERS_DATA) { $env:GLACIERS_DATA } else { "C:\glaciers_data" }
$out = "$data\release"
New-Item -ItemType Directory -Force $out | Out-Null
$tar = "$env:SystemRoot\System32\tar.exe"
foreach ($p in @(@("glacierwatch_web_data.zip", "web"), @("glacierwatch_raw.zip", "raw"), @("glacierwatch_models.zip", "models"))) {
    $zip = "$out\$($p[0])"
    if (Test-Path $zip) { Remove-Item $zip }
    Write-Host "Упаковка $($p[1]) -> $zip"
    & $tar -a -c -f $zip -C $data $p[1]
    if ($LASTEXITCODE -ne 0) { throw "Ошибка упаковки $($p[1])" }
}
Get-ChildItem $out | Select-Object Name, @{n = "МБ"; e = { [math]::Round($_.Length / 1MB, 1) } }
