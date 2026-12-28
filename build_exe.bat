@echo off
cd /d "%~dp0"
echo Cai thu vien...
python -m pip install --upgrade pillow pillow-heif tkinterdnd2 pyinstaller
echo Dong goi exe...
python -m PyInstaller --noconfirm --onefile --windowed --name ConvertToJPG --icon app.ico --add-data "app.ico;." --collect-all tkinterdnd2 --collect-all pillow_heif ConvertToJPG.py
echo.
echo Xong. File ConvertToJPG.exe nam trong thu muc dist.
pause
