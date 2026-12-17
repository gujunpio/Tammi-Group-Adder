# Tammi-Group-Adder

Windows desktop automation tool (Python + Playwright + Tkinter + SQLite) for adding phone numbers from an Excel workbook into a Tammi group chat (`https://tammi.vn/chat`), with persistent login, batch verification, crash-safe resume, and silent rate-limit detection.

- Implementation specification: [TAMMI_ADDER_IMPLEMENTATION.md](TAMMI_ADDER_IMPLEMENTATION.md)
- Tammi Web Design System: [DESIGN.md](DESIGN.md)
- Vietnamese end-user guide: [README_USER_vi.md](README_USER_vi.md)

## Quick start (development)

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m tammi_adder.app
```

## Packaging

```bat
build.bat
```

Outputs `dist\TammiAdder\TammiAdder.exe` and `dist\TammiAdder_v1.2.zip`.
