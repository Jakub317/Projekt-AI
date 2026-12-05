$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv_build")) {
    python -m venv .venv_build
}

.\.venv_build\Scripts\python.exe -m pip install --upgrade pip
.\.venv_build\Scripts\pip.exe install pyinstaller pystray pillow pyttsx3 edge-tts

.\.venv_build\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name "OmniPost_Pracownik" staff_tray_client.py

Write-Host ""
Write-Host "GOTOWE! Plik wykonywalny znajduje sie tutaj:" -ForegroundColor Green
Write-Host "$PSScriptRoot\dist\OmniPost_Pracownik.exe" -ForegroundColor Cyan
