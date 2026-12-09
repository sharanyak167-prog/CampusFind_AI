@echo off
cd /d "%~dp0"
echo Starting CampusFind AI server at http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
pause
