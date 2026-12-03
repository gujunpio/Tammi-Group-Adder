@echo off
setlocal

echo === Building TammiAdder (PyInstaller --onedir) ===
if not exist ".venv\Scripts\pyinstaller.exe" (
    echo Error: .venv\Scripts\pyinstaller.exe not found. Run pip install -r requirements.txt first.
    exit /b 1
)

if exist "build" rmdir /s /q "build"
if exist "dist\TammiAdder" rmdir /s /q "dist\TammiAdder"
if exist "dist\TammiAdder.zip" del /q "dist\TammiAdder.zip"

".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name TammiAdder ^
    --collect-all playwright ^
    tammi_adder\app.py

if errorlevel 1 (
    echo PyInstaller build failed!
    exit /b 1
)

copy /Y "README_USER_vi.md" "dist\TammiAdder\HUONG_DAN_SU_DUNG.md" >nul

echo Creating dist\TammiAdder.zip ...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\TammiAdder\*' -DestinationPath 'dist\TammiAdder.zip' -Force"

echo.
echo Build complete:
echo   Folder: dist\TammiAdder\TammiAdder.exe
echo   Zip   : dist\TammiAdder.zip
endlocal
