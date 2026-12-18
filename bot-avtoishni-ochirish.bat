@echo off
rem Botni to'xtatadi va Windows yonganda avtomatik ishga tushishni o'chiradi.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" "%~dp0xizmat.py" --uninstall
"%~dp0venv\Scripts\python.exe" "%~dp0xizmat.py" --stop
echo.
pause
