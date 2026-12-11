@echo off
rem Runs the application from the sources (development).
rem Portable build without Python: dist\OoT-Randomizer-windows\OoT-Randomizer.exe
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m oot_rando
) else (
    python -m oot_rando
)
if errorlevel 1 pause