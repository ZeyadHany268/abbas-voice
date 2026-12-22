#Requires -Version 5.1
<#
  عباس: تنصيب بأمر واحد.

  شغل من PowerShell:
      powershell -ExecutionPolicy Bypass -File .\setup.ps1

  خيارات:
      -SkipModels    من غير ما ينزل موديلات Whisper (هتتحمل أول تشغيل)
      -SkipVoice     من غير ما ينزل الصوت العربي المحلي
      -AutoStart     يشغل عباس مع الويندوز
      -NoShortcuts   من غير اختصارات على الديسكتوب وقائمة ابدأ
#>
[CmdletBinding()]
param(
    [switch]$SkipModels,
    [switch]$AutoStart,
    [switch]$NoShortcuts,
    [switch]$SkipVoice
)

# "Continue" عن قصد: في PowerShell 5.1 أي تحذير على stderr من أمر خارجي
# بيبقى خطأ قاتل لو خليناها Stop. بنتحقق من $LASTEXITCODE بنفسنا.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"

function Write-Step { param($Text) Write-Host ""; Write-Host "== $Text" -ForegroundColor Cyan }
function Write-Ok { param($Text) Write-Host "  [ok] $Text" -ForegroundColor Green }
function Write-Note { param($Text) Write-Host "  [!] $Text" -ForegroundColor Yellow }
function Write-Bad { param($Text) Write-Host "  [x] $Text" -ForegroundColor Red }

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv"
$venvPython = Join-Path $venv "Scripts\python.exe"
$venvPythonw = Join-Path $venv "Scripts\pythonw.exe"
$iconPath = Join-Path $root "abbas.ico"
$requirements = Join-Path $root "requirements.txt"

Write-Host ""
Write-Host "  عباس: مساعد صوتي عربي" -ForegroundColor White
Write-Host "  ---------------------" -ForegroundColor DarkGray

if (-not ($env:OS -eq "Windows_NT")) {
    Write-Bad "السكربت ده للويندوز بس."
    exit 1
}

if (-not (Test-Path $requirements)) {
    Write-Bad "مش لاقي requirements.txt جنب السكربت. شغل السكربت من فولدر المشروع."
    exit 1
}

# ---------------------------------------------------------------- python ----
function Get-PythonVersion {
    param([string]$Exe, [string[]]$Prefix)
    $arguments = @()
    if ($Prefix) { $arguments += $Prefix }
    $arguments += @("-c", "import sys; print('%d.%d' % sys.version_info[:2])")
    try {
        $output = & $Exe @arguments 2>$null
        if ($LASTEXITCODE -eq 0 -and "$output" -match '^3\.(10|11|12)$') {
            return "$output"
        }
    } catch { }
    return $null
}

function Find-Python {
    $candidates = @(
        @{ Exe = "py"; Prefix = @("-3.12") },
        @{ Exe = "py"; Prefix = @("-3.11") },
        @{ Exe = "py"; Prefix = @("-3.10") },
        @{ Exe = "python"; Prefix = @() }
    )
    foreach ($candidate in $candidates) {
        $version = Get-PythonVersion -Exe $candidate.Exe -Prefix $candidate.Prefix
        if ($version) {
            $candidate.Version = $version
            return $candidate
        }
    }
    return $null
}

Write-Step "بندور على Python"
$python = Find-Python
if ($null -eq $python) {
    Write-Note "مفيش Python مناسب. هحاول أسطبه بـ winget."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        try {
            winget install --id Python.Python.3.11 -e --source winget --accept-package-agreements --accept-source-agreements
        } catch {
            Write-Note "winget مقدرش يسطب: $($_.Exception.Message)"
        }
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
        $python = Find-Python
    }
}
if ($null -eq $python) {
    Write-Bad "مقدرتش ألاقي Python 3.10 - 3.12."
    Write-Host "  سطبه من https://www.python.org/downloads/windows/ (علم على Add python.exe to PATH) وشغل السكربت تاني."
    exit 1
}
Write-Ok "لقيت Python $($python.Version)"

# ------------------------------------------------------------------ venv ----
Write-Step "بعمل بيئة خاصة للمشروع (.venv)"
if (-not (Test-Path $venvPython)) {
    $prefix = @()
    if ($python.Prefix) { $prefix = $python.Prefix }
    Push-Location $root
    try {
        & $python.Exe @prefix -m venv $venv
    } finally {
        Pop-Location
    }
}
if (-not (Test-Path $venvPython)) {
    Write-Bad "مقدرتش أعمل البيئة. جرب: python -m venv .venv"
    exit 1
}
Write-Ok "البيئة جاهزة"

# -------------------------------------------------------------- packages ----
Write-Step "بسطّب المكتبات (أول مرة بتاخد كام دقيقة)"
Push-Location $root
try {
    & $venvPython -m pip install --upgrade pip wheel --quiet --disable-pip-version-check
    & $venvPython -m pip install -r $requirements --disable-pip-version-check
    $pipExit = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($pipExit -ne 0) {
    Write-Bad "فشل تسطيب المكتبات. شوف الرسالة فوق، وغالبًا المشكلة نت أو فايروول."
    exit 1
}
Write-Ok "المكتبات اتسطبتب"

# ---------------------------------------------------------------- models ----
if (-not $SkipModels) {
    Write-Step "بننزل موديلات Whisper (محتاج نت، حوالي 600 ميجا)"
    Push-Location $root
    try {
        & $venvPython -m abbas --download-models
        $modelsExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($modelsExit -ne 0) {
        Write-Note "الموديلات مش اتحملت كلها، هتتحمل أول تشغيل (محتاج نت)."
    }
} else {
    Write-Note "سيبنا الموديلات، هتتحمل أول تشغيل."
}

# ----------------------------------------------------------------- voice ----
if (-not $SkipVoice) {
    Write-Step "بننزل الصوت العربي المحلي (61 ميجا، مرة واحدة)"
    Push-Location $root
    try {
        & $venvPython -m abbas --install-voice
        $voiceExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($voiceExit -ne 0) {
        Write-Note "الصوت المحلي مش اتحمل. عباس هيشتغل بصوت ويندوز أو بالنت، وتقدر تجرب تاني: abbas --install-voice"
    }
} else {
    Write-Note "سيبنا الصوت المحلي."
}

# ------------------------------------------------------------ shortcuts ----
Write-Step "بنعمل الأيقونة والاختصارات"
Push-Location $root
try {
    & $venvPython -m abbas --make-icon $iconPath | Out-Null
} finally {
    Pop-Location
}

if (-not $NoShortcuts) {
    try {
        $shell = New-Object -ComObject WScript.Shell
        $targets = @(
            (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\عباس.lnk"),
            (Join-Path ([Environment]::GetFolderPath("Desktop")) "عباس.lnk")
        )
        foreach ($target in $targets) {
            $shortcut = $shell.CreateShortcut($target)
            $shortcut.TargetPath = $venvPythonw
            $shortcut.Arguments = '"' + (Join-Path $root "abbas.pyw") + '"'
            $shortcut.WorkingDirectory = $root
            $shortcut.Description = "عباس: مساعد صوتي عربي"
            if (Test-Path $iconPath) { $shortcut.IconLocation = $iconPath }
            $shortcut.Save()
        }
        Write-Ok "عملت اختصار على الديسكتوب وفي قائمة ابدأ"
    } catch {
        Write-Note "مقدرتش أعمل الاختصارات: $($_.Exception.Message)"
    }
}

# ------------------------------------------------------------- autostart ----
if ($AutoStart) {
    Write-Step "بظبط التشغيل مع الويندوز"
    Push-Location $root
    try {
        & $venvPython -m abbas --install-autostart
    } finally {
        Pop-Location
    }
}

# ------------------------------------------------------------- selfcheck ----
Write-Step "بنفحص كل حاجة"
Push-Location $root
try {
    & $venvPython -m abbas --selfcheck
    $checkExit = $LASTEXITCODE
} finally {
    Pop-Location
}

Write-Host ""
if ($checkExit -eq 0) {
    Write-Host "  خلصنا، كل حاجة تمام." -ForegroundColor Green
} else {
    Write-Host "  خلصنا، بس فيه حاجات محتاجة تتظبط (شوف اللي عليه x فوق)." -ForegroundColor Yellow
}
Write-Host ""
Write-Host "  تشغيل عباس:"
Write-Host "    - الاختصار على الديسكتوب، أو"
Write-Host "    - .\abbas.cmd"
Write-Host ""
Write-Host "  أول حاجة تقولها: (عباس) وبعدين أمرك."
Write-Host "  كل الأوامر: docs\COMMANDS.md"
Write-Host "  لو حاجة مش شغالة: docs\TROUBLESHOOTING.md"
Write-Host ""
