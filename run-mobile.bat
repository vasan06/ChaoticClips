@echo off
cd /d "%~dp0"
echo ChaoticClips on your PC: http://127.0.0.1:8000
echo On your phone, open http://YOUR_PC_LAN_IP:8000 using the same Wi-Fi.
echo Press Ctrl+C to stop the server.
py -3.12 -m uvicorn app:app --host 0.0.0.0 --port 8000
pause
