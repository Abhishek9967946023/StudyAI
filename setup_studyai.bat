@echo off
setlocal enabledelayedexpansion
title StudyAI - Environment Setup and Verification
color 0b

set "NO_PAUSE=0"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

echo =========================================================================
echo   StudyAI - Automated Environment Setup and Prerequisite Verification
echo =========================================================================
echo   This script prepares StudyAI to run cleanly on this computer:
echo   [1] Verifies Python (3.10+) and Node.js / npm
echo   [2] Resolves or creates the isolated Python virtual environment
echo   [3] Installs backend Python dependencies
echo   [4] Installs frontend React/Vite dependencies
echo   [5] Configures .env and generates a persistent local session key
echo   [6] Runs database migrations and system health diagnostics
echo =========================================================================
echo.

cd /d "%~dp0"

:: -------------------------------------------------------------------------
:: 1. Check Python
:: -------------------------------------------------------------------------
echo [1/6] Checking Python prerequisite...
set "PY_CMD="

py -3.12 --version >nul 2>&1
if !errorlevel! equ 0 set "PY_CMD=py -3.12"

if not defined PY_CMD (
    py -3.11 --version >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=py -3.11"
)
if not defined PY_CMD (
    py -3.10 --version >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=py -3.10"
)
if not defined PY_CMD (
    python --version >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=python"
)
if not defined PY_CMD (
    if exist "%~dp0backend\venv\Scripts\python.exe" (
        set "PY_CMD=%~dp0backend\venv\Scripts\python.exe"
    ) else if exist "%~dp0.venv\Scripts\python.exe" (
        set "PY_CMD=%~dp0.venv\Scripts\python.exe"
    )
)

if not defined PY_CMD (
    echo   [ERROR] Python is not installed or not in your system PATH!
    echo   Please install Python 3.12 from https://www.python.org/downloads/
    echo   Ensure "Add Python to PATH" is checked during installation.
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)
for /f "tokens=*" %%v in ('%PY_CMD% --version 2^>^&1') do echo   Found: %%v

:: -------------------------------------------------------------------------
:: 2. Check Node & npm
:: -------------------------------------------------------------------------
echo.
echo [2/6] Checking Node.js and npm prerequisites...
where node >nul 2>&1
if %errorlevel% neq 0 (
    echo   [ERROR] Node.js is not found in PATH!
    echo   Please install Node.js 20+ LTS from https://nodejs.org/
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)
for /f "tokens=*" %%v in ('node --version') do echo   Node.js: %%v
for /f "tokens=*" %%v in ('npm.cmd --version') do echo   npm:     v%%v

:: -------------------------------------------------------------------------
:: 3. Resolve or Create Virtual Environment
:: -------------------------------------------------------------------------
echo.
echo [3/6] Setting up Python virtual environment...
set "VENV_PY="
if exist "%~dp0.venv\Scripts\python.exe" (
    echo   Using existing virtual environment at .venv.
    set "VENV_PY=%~dp0.venv\Scripts\python.exe"
) else if exist "%~dp0backend\venv\Scripts\python.exe" (
    echo   Using existing virtual environment at backend\venv.
    set "VENV_PY=%~dp0backend\venv\Scripts\python.exe"
) else (
    echo   Creating clean virtual environment in backend\venv ...
    %PY_CMD% -m venv "%~dp0backend\venv"
    if !errorlevel! neq 0 (
        echo   [ERROR] Failed to create virtual environment!
        if "%NO_PAUSE%"=="0" pause
        exit /b 1
    )
    set "VENV_PY=%~dp0backend\venv\Scripts\python.exe"
)

:: -------------------------------------------------------------------------
:: 4. Install Backend Dependencies
:: -------------------------------------------------------------------------
echo.
echo [4/6] Verifying backend Python packages...
"%VENV_PY%" -c "import django, pypdf, requests, fitz, pytesseract, PIL, pdf2image, argon2, docx, pptx, reportlab" >nul 2>&1
if %errorlevel% equ 0 (
    echo   [OK] Core backend dependencies are already installed.
) else (
    echo   Installing backend Python packages from backend\requirements.txt ...
    "%VENV_PY%" -m pip install --upgrade pip >nul 2>&1
    "%VENV_PY%" -m pip install --disable-pip-version-check -r "%~dp0backend\requirements.txt"
    if !errorlevel! neq 0 (
        echo   [WARN] Full requirements install hit an issue; retrying core packages...
        "%VENV_PY%" -m pip install --disable-pip-version-check django pypdf requests pymupdf pytesseract pillow pdf2image argon2-cffi python-docx python-pptx reportlab
        if !errorlevel! neq 0 (
            echo   [ERROR] Failed to install core backend dependencies. Check Python/network setup.
            if "%NO_PAUSE%"=="0" pause
            exit /b 1
        )
    )
    echo   [OK] Backend dependencies installed successfully.
)

:: -------------------------------------------------------------------------
:: 5. Install Frontend Dependencies
:: -------------------------------------------------------------------------
echo.
echo [5/6] Verifying frontend dependencies...
cd /d "%~dp0frontend"
if exist "node_modules\vite\bin\vite.js" (
    echo   [OK] Frontend dependencies are already installed.
) else if exist package-lock.json (
    call npm ci --no-audit --no-fund
    if !errorlevel! neq 0 (
        echo   [WARN] npm ci encountered an issue, falling back to npm install...
        call npm install --no-audit --no-fund
    )
) else (
    call npm install --no-audit --no-fund
)
if %errorlevel% neq 0 (
    echo   [ERROR] Failed to install frontend dependencies!
    cd /d "%~dp0"
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)
cd /d "%~dp0"
echo   [OK] Frontend dependencies ready.

:: -------------------------------------------------------------------------
:: 6. Configure Environment File (.env) + Persistent Session Secret Key
:: -------------------------------------------------------------------------
echo.
echo [6/6] Configuring environment (.env), migrations, and diagnostics...
if not exist "%~dp0.env" (
    if exist "%~dp0.env.example" (
        echo   Creating initial .env from .env.example ...
        copy "%~dp0.env.example" "%~dp0.env" >nul
        echo   [OK] Created .env configuration.
    )
)

"%VENV_PY%" -c "import secrets, pathlib; p = pathlib.Path('.env'); txt = p.read_text(encoding='utf-8') if p.exists() else ''; need = ('DJANGO_SECRET_KEY=' not in txt) or ('studyai-change-this' in txt); lines = [l for l in txt.splitlines() if not l.startswith('DJANGO_SECRET_KEY=')] if need else []; key = secrets.token_urlsafe(48); (p.write_text('\n'.join(lines).rstrip() + f'\nDJANGO_SECRET_KEY={key}\n', encoding='utf-8'), print('  [OK] Generated persistent local DJANGO_SECRET_KEY in .env')) if need else print('  [OK] Persistent DJANGO_SECRET_KEY verified in .env')"

cd /d "%~dp0backend"
"%VENV_PY%" manage.py migrate --noinput
if %errorlevel% neq 0 (
    echo   [ERROR] Database migration check failed!
    cd /d "%~dp0"
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)

echo.
"%VENV_PY%" manage.py check_configuration
cd /d "%~dp0"

echo.
echo =========================================================================
echo   StudyAI Setup Completed Successfully!
echo =========================================================================
echo.
echo   To launch StudyAI anytime, simply run:
echo       start_studyai.bat
echo   or:
echo       npm start
echo =========================================================================
if "%NO_PAUSE%"=="0" pause
