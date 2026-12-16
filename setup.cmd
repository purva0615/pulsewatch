@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1 || (echo Install Python 3.13 with Windows launcher first. & exit /b 1)
where node >nul 2>&1 || (echo Install Node.js 22 LTS first. & exit /b 1)
where npm >nul 2>&1 || (echo npm is required. & exit /b 1)
if not exist .venv\Scripts\python.exe py -3.13 -m venv .venv || exit /b 1
call .venv\Scripts\activate.bat || exit /b 1
python -m pip install -r requirements-dev.txt || exit /b 1
python scripts\bootstrap_env.py || exit /b 1
python -m alembic upgrade head || exit /b 1
pushd frontend
call npm install --no-audit --no-fund
if errorlevel 1 (popd & exit /b 1)
call npm run build
if errorlevel 1 (popd & exit /b 1)
popd
echo Setup complete. Run verify.cmd, then start.cmd.
