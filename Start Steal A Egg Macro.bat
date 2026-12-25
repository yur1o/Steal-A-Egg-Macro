@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto failed
rem Install only when requirements.txt changed since the last install (comparing two
rem small files is instant; importing every library just to check took ~0.6 s).
fc /b requirements.txt .venv\installed-requirements.txt >nul 2>&1
if errorlevel 1 (
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
  copy /y requirements.txt .venv\installed-requirements.txt >nul
)
start "" ".venv\Scripts\pythonw.exe" "steal_a_egg_macro.py"
exit /b
:failed
echo Macro setup failed.
pause
