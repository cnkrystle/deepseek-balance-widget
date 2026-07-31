@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python deepseek_widget.py
pause
