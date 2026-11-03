Set-Location "c:\Users\reddy\Downloads\jarvis\nova\desktop-companion"
$host.UI.RawUI.WindowTitle = "NOVA JARVIS Desktop Companion"
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "    NOVA JARVIS Desktop Companion        " -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Logging into local NOVA instance (http://localhost:8000)..." -ForegroundColor Yellow
& ".\.venv\Scripts\python.exe" -m jarvis_companion
Write-Host "`nCompanion session finished. Press any key to exit..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")

