@echo off
setlocal
cd /d "%~dp0"
if not exist "H3Studio\.venv\Scripts\python.exe" (
  echo [ERROR] Run setup_h3_studio.bat first.
  pause
  exit /b 1
)
echo Finish jobs and close Studio and ComfyUI before updating the pinned engine.
"H3Studio\.venv\Scripts\python.exe" -X utf8 "H3Studio\update_comfyui.py" %*
if errorlevel 1 goto :failed
echo ComfyUI update completed.
pause
exit /b 0
:failed
echo ComfyUI update failed. Review the messages above.
pause
exit /b 1
