# One-time setup on Windows (PowerShell):
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned   (once, if scripts are blocked)
#   .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== Checking Python 3.11/3.12 ==" -ForegroundColor Cyan
$py = $null
foreach ($v in @("3.11", "3.12")) {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = $v; break } } catch {}
}
if (-not $py) {
    Write-Host "Python 3.11 not found. Install it with:  winget install Python.Python.3.11" -ForegroundColor Red
    exit 1
}
Write-Host "Using Python $py"

if (-not (Test-Path ".venv")) { & py "-$py" -m venv .venv }
$pip = ".\.venv\Scripts\python.exe -m pip"

Write-Host "== Installing PyTorch (CPU build) ==" -ForegroundColor Cyan
Invoke-Expression "$pip install --upgrade pip wheel"
Invoke-Expression "$pip install torch --index-url https://download.pytorch.org/whl/cpu"

Write-Host "== Installing requirements ==" -ForegroundColor Cyan
Invoke-Expression "$pip install -r requirements.txt"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env - put your GEMINI_API_KEY in it (https://aistudio.google.com/apikey)" -ForegroundColor Yellow
}

Write-Host "== espeak-ng (only needed by the Kokoro fallback for Hindi) ==" -ForegroundColor Cyan
$espeak = (Get-Command espeak-ng -ErrorAction SilentlyContinue) -or (Test-Path "C:\Program Files\eSpeak NG\espeak-ng.exe")
if (-not $espeak) {
    Write-Host "espeak-ng not found. Install the .msi from https://github.com/espeak-ng/espeak-ng/releases" -ForegroundColor Yellow
    Write-Host "(Kokoro's pip package often bundles it via espeakng-loader; check_system.py will confirm.)" -ForegroundColor Yellow
}

Write-Host "== Downloading models (~2 GB: Parakeet, Supertonic-3, Whisper-Hinglish, embeddings; one time) ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe scripts\setup\download_models.py

Write-Host "== Browser voice-detector files (~14 MB, served locally instead of the CDN) ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe scripts\setup\fetch_vendor.py

Write-Host "== System check ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe scripts\setup\check_system.py

Write-Host "`nDone. Start with  .\run.ps1  and open http://127.0.0.1:8000 in Chrome/Edge." -ForegroundColor Green
