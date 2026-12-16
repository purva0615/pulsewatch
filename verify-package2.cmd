@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat || exit /b 1
set PW_TEST_DATABASE_URL=
set REPORT=%USERPROFILE%\Downloads\PulseWatch-Package-2-verification.txt
(echo PulseWatch Package 2 combined verification & python --version & node --version) > "%REPORT%" 2>&1
python -m pip check >> "%REPORT%" 2>&1
if errorlevel 1 goto fail
python -m compileall -q pulsewatch scripts migrations tests >> "%REPORT%" 2>&1
if errorlevel 1 goto fail
python -m pytest -q >> "%REPORT%" 2>&1
if errorlevel 1 goto fail
pushd frontend
call npm run build >> "%REPORT%" 2>&1
if errorlevel 1 (popd & goto fail)
popd
python -m alembic current >> "%REPORT%" 2>&1
if errorlevel 1 goto fail
python -m scripts.smoke_ai >> "%REPORT%" 2>&1
if errorlevel 1 goto fail
echo PASS: local tests, frontend build and live API smoke. Actual provider inference and PostgreSQL verification separate. >> "%REPORT%"
type "%REPORT%"
exit /b 0
:fail
echo FAIL: see report. >> "%REPORT%"
type "%REPORT%"
exit /b 1
