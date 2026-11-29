@echo off
chcp 65001 >nul
title Creation du raccourci Bureau BOITIER-CODE
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = (Resolve-Path '%~dp0').Path.TrimEnd('\');" ^
  "$desk = [Environment]::GetFolderPath('Desktop');" ^
  "$lnk = Join-Path $desk 'BOITIER-CODE.lnk';" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$s = $ws.CreateShortcut($lnk);" ^
  "$s.TargetPath = Join-Path $root 'Lancer_BOITIER-CODE.bat';" ^
  "$s.WorkingDirectory = $root;" ^
  "$s.IconLocation = (Join-Path $root 'aider\studio\static\logo.ico') + ',0';" ^
  "$s.Description = 'Lancer BOITIER-CODE';" ^
  "$s.WindowStyle = 7;" ^
  "$s.Save();"

if %errorlevel% equ 0 (
    echo ==============================================================
    echo   Raccourci cree avec succes sur votre Bureau Windows !
    echo   Vous pouvez desormais lancer BOITIER-CODE en double-cliquant
    echo   sur l'icone hexagonale BOITIER-CODE sur votre Bureau.
    echo ==============================================================
) else (
    echo Impossible de creer automatiquement le raccourci sur le Bureau.
)
pause
