@echo off
cd /d "%~dp0"
setlocal
if not exist ai_studio\.venv\Scripts\python.exe (
  py -3.12 -m venv ai_studio\.venv || goto failed
)
ai_studio\.venv\Scripts\python.exe -m pip install -r requirements.txt -r ai_studio\requirements.txt || goto failed
pushd ai_studio\web
call npm.cmd ci --no-audit --no-fund
if errorlevel 1 (
  popd
  goto failed
)
call npm.cmd run build
if errorlevel 1 (
  popd
  goto failed
)
popd
echo Clipper: http://127.0.0.1:8000/
echo AI Studio: http://127.0.0.1:8000/studio/
ai_studio\.venv\Scripts\python.exe -m uvicorn app.unified:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
if errorlevel 1 goto failed
exit /b 0

:failed
pause
exit /b 1
