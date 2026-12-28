@echo off
cd /d "%~dp0"
echo Cai thu vien...
python -m pip install --upgrade pillow pillow-heif tkinterdnd2 numpy onnxruntime-directml pypdfium2 pyinstaller
echo Dong goi exe...
python -m PyInstaller --noconfirm --onefile --windowed --name XpressConvert --icon app.ico --add-data "app.ico;." --add-data "models;models" --collect-all tkinterdnd2 --collect-all onnxruntime --collect-all pypdfium2 --collect-all pypdfium2_raw --collect-all pillow_heif ConvertToJPG.py
echo.
echo Xong. File XpressConvert.exe nam trong thu muc dist.
pause
