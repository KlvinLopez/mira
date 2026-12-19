@echo off
rem Mira as administrator, straight from this folder (no install needed): it also clicks in
rem administrator windows (Task Manager, installers). Windows asks for permission each time.
rem Mira como administrador, desde esta carpeta (sin instalar): tambien hace clic en ventanas
rem de administrador (Administrador de tareas, instaladores). Windows pide permiso cada vez.
rem Without administrator / sin administrador:  py -3.12 -m mira
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -m mira.launch --admin %*
) else (
  py -3.12 -m mira.launch --admin %*
)
if errorlevel 1 pause
