@echo off
setlocal
if exist "%ProgramFiles%\Python311\python.exe" (
  "%ProgramFiles%\Python311\python.exe" "%~dp0native_demo.py"
  exit /b
)
where py.exe >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0native_demo.py"
  exit /b
)
echo Run Open-Inferno.cmd and choose CS2 native playback.
pause
