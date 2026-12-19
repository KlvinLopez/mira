@echo off
rem Mira como administrador: tu mirada apunta y el presentador hace clic, tambien en las
rem ventanas de administrador (Administrador de tareas, instaladores, configuracion).
rem Windows pide permiso de administrador cada vez que lo abres.
rem Sin administrador, desde esta carpeta:  py -3.12 -m mira
fltmc >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  if errorlevel 1 (echo No se abrio como administrador. & pause)
  exit /b
)
title Mira
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -m mira
) else (
  py -3.12 -m mira
)
pause
