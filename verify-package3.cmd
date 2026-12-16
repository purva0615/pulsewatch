@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat || exit /b 1
set PW_TEST_DATABASE_URL=
set "REPORT=%USERPROFILE%\Downloads\PulseWatch-Package-3-verification.txt"
(echo PulseWatch Package 3 verification & python --version & node --version) > "%REPORT%" 2>&1
python -m pip check >> "%REPORT%" 2>&1 || goto fail
python -m compileall -q pulsewatch scripts migrations tests >> "%REPORT%" 2>&1 || goto fail
python -m pytest -q >> "%REPORT%" 2>&1 || goto fail
pushd frontend
call npm run build >> "%REPORT%" 2>&1
if errorlevel 1 (popd & goto fail)
popd
python -m alembic current >> "%REPORT%" 2>&1 || goto fail
python -m scripts.benchmark >> "%REPORT%" 2>&1 || goto fail
echo PASS local regression, build, migration state and synthetic benchmark. Hosted and CI evidence separate. >> "%REPORT%"
type "%REPORT%"
python -m scripts.verify_hosted
exit /b %ERRORLEVEL%
:fail
echo FAIL: local verification. >> "%REPORT%"
type "%REPORT%"
exit /b 1
