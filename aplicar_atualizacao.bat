@echo off
chcp 65001 >nul
title J.A.R.V.I.S. - Aplicando atualização
echo.
echo  Aplicando a atualização preparada do J.A.R.V.I.S....
echo  Feche o Jarvis antes de continuar, se ele estiver aberto.
echo.
powershell -ExecutionPolicy Bypass -File "%~dp0aplicar_atualizacao.ps1"
echo.
pause
