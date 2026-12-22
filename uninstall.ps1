#Requires -Version 5.1
<#
  شيل عباس من الجهاز: التشغيل التلقائي + الاختصارات + البيئة.
  الملفات بتاعتك (الإعدادات واللوج) مش بتتمسح.
#>
[CmdletBinding()]
param([switch]$KeepVenv)

$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $root ".venv\Scripts\python.exe"

Write-Host "بشيل التشغيل مع الويندوز..." -ForegroundColor Cyan
if (Test-Path $venvPython) {
    & $venvPython -m abbas --remove-autostart
}

Write-Host "بشيل الاختصارات..." -ForegroundColor Cyan
$shortcuts = @(
    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\عباس.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "عباس.lnk")
)
foreach ($shortcut in $shortcuts) {
    if (Test-Path $shortcut) { Remove-Item $shortcut -Force }
}

if (-not $KeepVenv) {
    Write-Host "بشيل البيئة (.venv)..." -ForegroundColor Cyan
    if (Test-Path (Join-Path $root ".venv")) { Remove-Item (Join-Path $root ".venv") -Recurse -Force }
}

Write-Host "تمام. الإعدادات واللوج لسه موجودين في %APPDATA%\Abbas" -ForegroundColor Green
