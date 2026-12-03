@echo off
rem Double-click to open VLK Username Logger. pythonw runs it without a console window.
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw vlk_app.py) || (start "" /min python vlk_app.py)
