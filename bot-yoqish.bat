@echo off
rem UniRoom botini fonda ishga tushiradi va Windows yonganda o'zi yonadigan qiladi.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" "%~dp0xizmat.py" --install
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0xizmat.py"
"%~dp0venv\Scripts\python.exe" "%~dp0xizmat.py" --status --wait
echo.
echo Bu oynani yopish mumkin - bot fonda ishlayveradi.
echo To'xtatish: bot-toxtatish.bat    Holati: bot-holati.bat    Jurnal: bot.log
pause
