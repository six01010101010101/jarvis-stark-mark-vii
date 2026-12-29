@echo off
chcp 65001 >nul
title J.A.R.V.I.S. // PUBLICAR NO GITHUB (versao publica, sem dados pessoais)
color 0B
cd /d "%~dp0"

echo ===============================================================================
echo        J.A.R.V.I.S. - PUBLICAR NO GITHUB SEM DADOS PESSOAIS
echo ===============================================================================
echo  O repositorio e publico. Este atalho monta uma copia limpa (sem .env, memoria,
echo  configuracoes, e-mails ou telefone) e confere tudo antes de enviar.
echo.

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

"%PYTHON_EXE%" tools\publicar_github.py
if errorlevel 2 goto fim
if errorlevel 1 (
    echo.
    echo [PAROU] Apareceu algum dado pessoal ou chave. Nada foi enviado.
    goto fim
)

echo.
set /p "RESPOSTA=Enviar esta versao para o GitHub agora? (S/N): "
if /i not "%RESPOSTA%"=="S" goto fim
"%PYTHON_EXE%" tools\publicar_github.py --enviar

:fim
echo.
pause
