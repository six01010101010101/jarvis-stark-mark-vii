@echo off
chcp 65001 >nul
title J.A.R.V.I.S. - Abrir
cd /d "%~dp0"

echo ============================================================
echo   J.A.R.V.I.S. - STARK INDUSTRIES MARK VII
echo ============================================================
echo.
echo Abrindo o Jarvis...
echo Na primeira vez, ele instala tudo sozinho - pode demorar
echo alguns minutos. Nas proximas vezes, abre rapidinho.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0abrir_jarvis.ps1"

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERRO] Algo deu errado ao abrir o Jarvis. Codigo: %ERRORLEVEL%
    echo Leia a mensagem acima, confira sua conexao com a internet
    echo e tente de novo. Se continuar falhando, avise o Dog.
    echo.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo Pronto! O Jarvis foi aberto. Bom uso, senhor.
timeout /t 3 >nul
