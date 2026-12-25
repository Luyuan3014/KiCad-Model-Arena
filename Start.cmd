@echo off
cd /d "%~dp0"
python -B arena.py
if errorlevel 1 pause
