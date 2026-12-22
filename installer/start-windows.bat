@echo off
setlocal
cd /d "%~dp0"

if not exist "backend\.env" (
  > "backend\.env" echo UPSTREAM_3D_PROVIDER=sample
  >> "backend\.env" echo SAMPLE_GLB_PATH=../web/samples/demo.glb
  >> "backend\.env" echo ALLOWED_ORIGINS=http://127.0.0.1:5173,http://localhost:5173
)

set "VENV_PY=%~dp0backend\.venv\Scripts\python.exe"
if exist "%VENV_PY%" goto deps_ready

set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
  where python >nul 2>nul
  if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
  echo Python 3 is required to run Meshy Replica.
  echo Install Python from https://www.python.org/downloads/ and try again.
  pause
  exit /b 1
)

echo Creating backend virtual environment...
%PY_CMD% -m venv "%~dp0backend\.venv"
if errorlevel 1 (
  echo Failed to create the backend virtual environment.
  pause
  exit /b 1
)

echo Installing backend dependencies...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%~dp0backend\requirements.txt"
if errorlevel 1 (
  echo Failed to install backend dependencies.
  pause
  exit /b 1
)

:deps_ready
start "Meshy Replica Backend" /D "%~dp0backend" "%~dp0backend\.venv\Scripts\uvicorn.exe" app.main:app --host 127.0.0.1 --port 8000 --env-file ".env"
start "Meshy Replica Web" /D "%~dp0web" "%~dp0backend\.venv\Scripts\python.exe" -m http.server 5173 --bind 127.0.0.1

timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:5173"
endlocal
