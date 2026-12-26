@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -B -X utf8 -m dot_omni start
pause
