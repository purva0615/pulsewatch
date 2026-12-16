@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.cmd first. & exit /b 1)
call .venv\Scripts\activate.bat
set PW_TEST_DATABASE_URL=
(echo PulseWatch Package 1 combined verification & python --version & node --version & echo === Dependency check ===) > verification.txt 2>&1
python -m pip check >> verification.txt 2>&1
if errorlevel 1 goto fail
echo === Python compilation === >> verification.txt
python -m compileall -q pulsewatch scripts migrations tests >> verification.txt 2>&1
if errorlevel 1 goto fail
echo === Automated SQLite suite (isolated temporary DBs) === >> verification.txt
python -m pytest -q >> verification.txt 2>&1
if errorlevel 1 goto fail
echo === React build === >> verification.txt
pushd frontend
call npm run build >> ..\verification.txt 2>&1
if errorlevel 1 (popd & goto fail)
popd
echo === Local migration state === >> verification.txt
python -m alembic current >> verification.txt 2>&1
if errorlevel 1 goto fail
echo === Live API and actual AI Gateway client smoke === >> verification.txt
python -m scripts.smoke >> verification.txt 2>&1
if errorlevel 1 goto fail
echo PASS: local automated verification and smoke. PostgreSQL and Telegram delivery remain separate verification. >> verification.txt
type verification.txt
exit /b 0
:fail
echo FAIL: see output above. >> verification.txt
type verification.txt
exit /b 1
