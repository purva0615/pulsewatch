@echo off
setlocal
cd /d "%~dp0"
if not exist .env (echo Existing Package 1 .env missing. Stop and check directory. & exit /b 1)
if not exist .venv\Scripts\python.exe (echo Existing virtual environment missing. Run setup.cmd. & exit /b 1)
call .venv\Scripts\activate.bat || exit /b 1
python -m scripts.backup_package1 || exit /b 1
python -m alembic upgrade head || exit /b 1
pushd frontend
call npm run build
if errorlevel 1 (popd & exit /b 1)
popd
echo Package 2 upgrade complete. Run start.cmd then verify-package2.cmd.
