@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
title CodeRace
py -3 --version >nul 2>&1
if errorlevel 1 (python start.py) else (py -3 start.py)
echo.
pause
