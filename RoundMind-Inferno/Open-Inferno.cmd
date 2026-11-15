@echo off
setlocal
if exist "%LocalAppData%\Programs\Python\Python311\python.exe" (
  "%LocalAppData%\Programs\Python\Python311\python.exe" "%~dp0serve.py"
  if not errorlevel 1 exit /b 0
)
where py.exe >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0serve.py"
  if not errorlevel 1 exit /b 0
)
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "$p = Get-ChildItem -LiteralPath 'C:\Program Files\WindowsApps' -Directory -Filter 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue ^| Sort-Object Name -Descending ^| ForEach-Object { Join-Path $_.FullName 'dependencies\python\python.exe' } ^| Where-Object { Test-Path -LiteralPath $_ } ^| Select-Object -First 1; if ($p) { $p }"`) do (
  "%%P" "%~dp0serve.py"
  if not errorlevel 1 exit /b 0
)
start "" "%~dp0Inferno.html"
