Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
Start-Process "http://127.0.0.1:8000"
& .\.venv\Scripts\python.exe -m backend.main
