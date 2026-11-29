@echo off
chcp 65001 >nul
title BOITIER-CODE
cd /d "%~dp0"

set "PY_CMD="
python --version >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_CMD=python"
) else (
    py -3 --version >nul 2>&1
    if %errorlevel% equ 0 (
        set "PY_CMD=py -3"
    )
)

if "%PY_CMD%"=="" (
    echo ==============================================================
    echo   Python n'a pas ete detecte sur cet ordinateur.
    echo   Installez Python 3.12 depuis https://www.python.org/downloads/
    echo   en cochant la case "Add Python to PATH".
    echo ==============================================================
    pause
    exit /b 1
)

%PY_CMD% "%~dp0aider\studio\setup_deps.py" --check >nul 2>&1
if %errorlevel% neq 0 (
    %PY_CMD% "%~dp0aider\studio\setup_deps.py" --no-pause
    if %errorlevel% neq 0 (
        pause
        exit /b 1
    )
    echo.
)

echo ==============================================================
echo   Demarrage de l'application BOITIER-CODE...
echo   Ouverture dans sa propre fenetre logicielle independante.
echo   ^(Reduisez cette fenetre pendant que vous travaillez^)
echo ==============================================================
%PY_CMD% "%~dp0studio.py"
if %errorlevel% neq 0 (
    echo.
    echo Une erreur inattendue s'est produite au lancement.
    pause
)
