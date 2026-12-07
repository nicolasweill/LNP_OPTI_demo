@echo off
REM LNP-OPTI launcher for Windows: double-click. / Lanceur Windows : double-clic.
REM First launch installs a private Python in the "runtime" folder (internet needed, a few minutes).
title LNP-OPTI
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0outils\demarrer.ps1" %*
if errorlevel 1 (
  echo.
  echo The application stopped with an error. / L'application s'est arretee sur une erreur.
  pause
)
