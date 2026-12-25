@echo off
cd /d "%~dp0"
python -B src/arena.py
if errorlevel 1 pause
