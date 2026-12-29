@echo off
chcp 65001 >nul
pip install -r requirements.txt
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "AlArabia_Medical_Diagnostics" ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  app\main.py
echo.
echo Built: dist\AlArabia_Medical_Diagnostics.exe
pause
