Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
# https when .env has a certificate (scripts/setup/make_cert.py), so phones get the mic
$scheme = if ((Test-Path .env) -and (Select-String -Path .env -Pattern '^\s*SSL_CERTFILE=\S' -Quiet)) { "https" } else { "http" }
Start-Process "${scheme}://127.0.0.1:8000"
& .\.venv\Scripts\python.exe -m backend.main
