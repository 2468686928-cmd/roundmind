@echo off
setlocal
cd /d "%~dp0roundmind-collector"
if exist "dist-inferno-library\RoundMind.exe" (
  start "" "dist-inferno-library\RoundMind.exe"
  exit /b 0
)
echo RoundMind baseline executable is missing: dist-inferno-library\RoundMind.exe
pause
exit /b 1
