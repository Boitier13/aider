@echo off
chcp 65001 >nul
title Creation du raccourci Bureau BOITIER-CODE
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = (Resolve-Path '%~dp0').Path.TrimEnd('\');" ^
  "Get-ChildItem -LiteralPath $root -Include '*.exe','*.bat' -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue;" ^
  "$exe = Join-Path $root 'BOITIER-CODE.exe';" ^
  "$bat = Join-Path $root 'Lancer_BOITIER-CODE.bat';" ^
  "$ico = Join-Path $root 'aider\studio\static\logo.ico';" ^
  "$desk = [Environment]::GetFolderPath('Desktop');" ^
  "$lnk = Join-Path $desk 'BOITIER-CODE.lnk';" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$s = $ws.CreateShortcut($lnk);" ^
  "if (Test-Path -LiteralPath $exe) { $s.TargetPath = $exe; $s.IconLocation = $exe + ',0'; $s.WindowStyle = 1; }" ^
  "else { $s.TargetPath = $bat; $s.IconLocation = $ico + ',0'; $s.WindowStyle = 7; }" ^
  "$s.WorkingDirectory = $root;" ^
  "$s.Description = 'Lancer BOITIER-CODE';" ^
  "$s.Save();"

if %errorlevel% equ 0 (
    echo ==============================================================
    echo   Raccourci cree avec succes sur votre Bureau Windows !
    echo   Vous pouvez lancer BOITIER-CODE depuis votre Bureau ou
    echo   faire un clic droit sur BOITIER-CODE.exe pour choisir
    echo   "Epingler a la barre des taches".
    echo ==============================================================
) else (
    echo Impossible de creer automatiquement le raccourci sur le Bureau.
)
pause
