@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime\Scripts\python.exe" (
  echo Follow the Python setup in README.md first.
  pause
  exit /b 1
)
set "output=reports\demo-%RANDOM%-%RANDOM%"
".runtime\Scripts\python.exe" -m investigator demo --offline --out "%output%"
if errorlevel 1 (
  pause
  exit /b 1
)
for /d %%D in ("%output%\*") do start "" "%%D\report.html"
