@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    py -3 -m venv .venv || goto failed
)
if not exist .venv\studio-multimodal-ready (
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
    .venv\Scripts\python.exe -m playwright install chromium || goto failed
    echo Ready > .venv\studio-multimodal-ready
)
.venv\Scripts\python.exe studio.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup failed. Check README.md and the messages above.
pause
exit /b 1
