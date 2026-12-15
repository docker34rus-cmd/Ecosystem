@echo off
cd /d "%~dp0"
py -3 -m pip install pyinstaller
py -3 build.py
pause
