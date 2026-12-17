@echo off
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
title J.A.R.V.I.S. // STARK INDUSTRIES MARK VII
color 0B
cd /d "%~dp0"

echo ===============================================================================
echo                J.A.R.V.I.S. - STARK INDUSTRIES MARK VII
echo ===============================================================================
rem v1.4.0: sem "taskkill /IM pythonw.exe" (matava QUALQUER programa Python
rem aberto no PC). Instancia unica ja e garantida pelo proprio Jarvis.
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "JarvisAssistant" /f >nul 2>&1

echo [STARK HUD] Localizando ambiente Python...
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo.
echo ===============================================================================
echo [STARK HUD] Inicializando instancia unica do J.A.R.V.I.S. Mark VII...
echo ===============================================================================
echo.

"%PYTHON_EXE%" -u -m jarvis

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ALERTA] Aplicacao finalizada com codigo de saida: %ERRORLEVEL%.
)
echo.
echo Pressione qualquer tecla para fechar esta janela...
pause >nul
