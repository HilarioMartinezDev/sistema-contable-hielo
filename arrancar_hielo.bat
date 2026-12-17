@echo off
cd /d "C:\Users\hilar\Downloads\MisProyectos\sistema-contable-hielo"
if not exist "venv\Scripts\activate.bat" (
  echo No se encontro venv\Scripts\activate.bat
  pause
  exit /b 1
)
call venv\Scripts\activate.bat
start "" "http://localhost:8000"
uvicorn main:app --reload