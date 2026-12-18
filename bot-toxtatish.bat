@echo off
rem Fonda ishlab turgan botni to'xtatadi. Avtomatik ishga tushish yoqilgan holda qoladi.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" "%~dp0xizmat.py" --stop
echo.
echo Eslatma: kompyuter qayta yonganda bot yana o'zi ishga tushadi.
echo Buni ham o'chirish uchun: bot-avtoishni-ochirish.bat
pause
