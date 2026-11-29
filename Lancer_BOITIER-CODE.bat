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

%PY_CMD% -c "import litellm, git" >nul 2>&1
if %errorlevel% neq 0 (
    echo ==============================================================
    echo   Premiere utilisation sur cet ordinateur :
    echo   Installation automatique des composants internes...
    echo   ^(Cette operation n'a lieu qu'une seule fois, patientez...^)
    echo ==============================================================
    %PY_CMD% -m pip install --no-cache-dir --disable-pip-version-check -e "%~dp0"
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
