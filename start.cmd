@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.cmd first. & exit /b 1)
start "PulseWatch API" /D "%CD%" cmd /k ".venv\Scripts\python.exe -m uvicorn pulsewatch.main:app --host 127.0.0.1 --port 8001"
start "PulseWatch Worker" /D "%CD%" cmd /k ".venv\Scripts\python.exe -m pulsewatch.worker"
start "PulseWatch AI Worker" /D "%CD%" cmd /k ".venv\Scripts\python.exe -m pulsewatch.ai_worker"
echo API, monitoring worker and AI worker windows launched. Wait until API startup completes, then open http://127.0.0.1:8001 .
echo Stop each window with Ctrl+C. Closing the launcher alone does not stop them.
