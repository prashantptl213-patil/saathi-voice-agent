# Use Saathi on your phone over a USB cable: nothing goes over Wi-Fi or the office network.
# The phone opens http://localhost:8000, which this forwards to Saathi on this PC. Browsers treat localhost
# as secure, so the microphone works without any certificate.
#
# Once on the phone: Settings > About phone > tap "Build number" 7 times, then
# Settings > Developer options > turn on "USB debugging". Plug in the cable and tap "Allow" on the phone.

$adb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
if (-not (Test-Path $adb)) { Write-Host "adb not found at $adb" -ForegroundColor Red; exit 1 }

& $adb start-server | Out-Null
$devices = & $adb devices | Select-String "\tdevice$"
if (-not $devices) {
    Write-Host "No phone found. Plug it in, turn on USB debugging, and tap 'Allow' on the phone." -ForegroundColor Yellow
    & $adb devices
    exit 1
}
& $adb reverse tcp:8000 tcp:8000 | Out-Null
Write-Host "Done. On the phone open  http://localhost:8000  (Chrome or the Saathi app)." -ForegroundColor Green
Write-Host "Keep the cable plugged in and .\run.ps1 running. Run this again after re-plugging the phone."
