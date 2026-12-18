@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
python -B deepseek_preview.py
if errorlevel 1 pause
