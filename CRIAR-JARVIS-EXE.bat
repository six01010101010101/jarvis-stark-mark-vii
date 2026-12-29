@echo off
chcp 65001 >nul
title J.A.R.V.I.S. - Criar executavel (opcional, avancado)
cd /d "%~dp0"

echo ============================================================
echo   CRIAR O Jarvis.exe (opcional - SOMENTE NO WINDOWS)
echo ============================================================
echo.
echo Isto gera um executavel de verdade em dist\Jarvis\Jarvis.exe
echo usando o PyInstaller. NAO e necessario para usar o Jarvis:
echo o CLIQUE-PARA-ABRIR-O-JARVIS.bat ja abre o programa.
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente nao encontrado. Abra o Jarvis uma vez pelo
    echo CLIQUE-PARA-ABRIR-O-JARVIS.bat antes de criar o executavel.
    echo.
    pause
    exit /b 1
)

echo Instalando o PyInstaller no ambiente...
".venv\Scripts\python.exe" -m pip install pyinstaller
if %ERRORLEVEL% NEQ 0 (
    echo [ERRO] Falha ao instalar o PyInstaller.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo Gerando o executavel (pode demorar alguns minutos)...
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm jarvis.spec
if %ERRORLEVEL% NEQ 0 (
    echo [ERRO] Falha ao gerar o executavel. Leia as mensagens acima.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo Pronto! O executavel esta em: dist\Jarvis\Jarvis.exe
echo (Leve a pasta dist\Jarvis inteira junto - o .exe precisa dela.)
echo.
pause
