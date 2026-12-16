@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Existing Package 2 required. & exit /b 1)
call .venv\Scripts\activate.bat || exit /b 1
python -m scripts.backup_package1 || exit /b 1
python -m pip check || exit /b 1
python -m alembic upgrade head || exit /b 1
echo Package 3 source upgrade complete. Existing local config and database retained.
