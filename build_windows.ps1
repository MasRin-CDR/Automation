$ErrorActionPreference = "Stop"

python -m pip install --upgrade pip
pip install -r requirements.txt

python -m PyInstaller `
  --noconfirm `
  --onefile `
  --windowed `
  --name "Auto Scroll & Copy Extractor" `
  --collect-all customtkinter `
  --collect-all pywinauto `
  --collect-all comtypes `
  --add-data ".env;." `
  main.py

Write-Host "Build complete: dist\Auto Scroll & Copy Extractor.exe"
