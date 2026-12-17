@echo off
cd /d "%~dp0"
".venv\Scripts\pythonw.exe" -m tammi_adder.app --ui tk
