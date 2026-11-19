@echo off
setlocal
cd /d "%~dp0"
if not exist "H3Studio\.venv\Scripts\python.exe" (
  echo [ERROR] Run setup_h3_studio.bat first.
  pause
  exit /b 1
)
echo Install the author-released DMAD H3 8-step ComfyUI LoRA.
echo Requires the existing H3 FL2VA checkpoint, encoder and FP16 video / FP32 audio VAEs.
"H3Studio\.venv\Scripts\python.exe" "H3Studio\setup_dmad_h3.py" %*
if errorlevel 1 (
  echo [ERROR] Installation failed. Existing models and partial downloads were preserved.
  pause
  exit /b 1
)
pause
