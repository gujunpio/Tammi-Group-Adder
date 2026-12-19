@echo off
setlocal

echo === Building TammiAdder (PyInstaller --onedir) ===
if not exist ".venv\Scripts\pyinstaller.exe" (
    echo Error: .venv\Scripts\pyinstaller.exe not found. Run pip install -r requirements.txt first.
    exit /b 1
)

set "ZIP_PATH=dist\TammiAdder_v1.4.3.zip"

if exist "build" rmdir /s /q "build"
if exist "dist\TammiAdder" rmdir /s /q "dist\TammiAdder"
if exist "dist\TammiAdder.zip" del /q "dist\TammiAdder.zip"
if exist "%ZIP_PATH%" del /q "%ZIP_PATH%"

".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name TammiAdder ^
    --icon "tammi_adder\assets\tammi_adder.ico" ^
    --add-data "tammi_adder\assets;tammi_adder\assets" ^
    --add-data "tammi_adder\webui;tammi_adder\webui" ^
    --collect-all webview ^
    --collect-all pythonnet ^
    --collect-all clr_loader ^
    --collect-all playwright ^
    --collect-data certifi ^
    tammi_adder\app.py

if errorlevel 1 (
    echo PyInstaller build failed!
    exit /b 1
)

copy /Y "README_USER_vi.md" "dist\TammiAdder\HUONG_DAN_SU_DUNG.md" >nul
echo @echo off > "dist\TammiAdder\Mo_GiaoDien_DuPhong.bat"
echo start "" "%%~dp0TammiAdder.exe" --ui tk >> "dist\TammiAdder\Mo_GiaoDien_DuPhong.bat"

echo Creating %ZIP_PATH% ...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\TammiAdder\*' -DestinationPath '%ZIP_PATH%' -Force"

echo.
echo Build complete:
echo   Folder: dist\TammiAdder\TammiAdder.exe
echo   Zip   : %ZIP_PATH%
endlocal
