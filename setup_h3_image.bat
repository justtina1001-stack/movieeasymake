@echo off
setlocal
cd /d "%~dp0"
if not exist "H3Studio\.venv\Scripts\python.exe" (
  echo [ERROR] Run setup_h3_studio.bat first.
  pause
  exit /b 1
)
echo Install the official MiniMax-H3-Image W4A8 generation and editing weights.
echo Reuses a verified existing H3 Qwen3-VL encoder when available.
echo Requires ComfyUI 0.45.0 or later. This installer does not update the engine.
echo Model license: https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/5f90473023975e6271b0ed1dd84c4e88e4bbc6d3/LICENSE
"H3Studio\.venv\Scripts\python.exe" "H3Studio\setup_h3_image.py" %*
if errorlevel 1 (
  echo [ERROR] Installation failed. Existing models and partial downloads were preserved.
  pause
  exit /b 1
)
pause
