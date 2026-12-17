@echo off
chcp 65001 >nul
title J.A.R.V.I.S. - Remover atalhos
cd /d "%~dp0"
echo ============================================================
echo   J.A.R.V.I.S. - REMOVER ATALHOS
echo ============================================================
echo.
echo Isto remove o atalho "Jarvis" da Area de Trabalho e do Menu
echo Iniciar e tira o Jarvis da inicializacao do Windows.
echo.
echo NADA dos seus dados e apagado: .env, memoria (jarvis_memory.db),
echo configuracoes.json e logs continuam nesta pasta. Para apagar o
echo programa de vez, depois e so excluir esta pasta manualmente.
echo.
choice /C SN /M "Remover os atalhos agora"
if errorlevel 2 (
    echo Nada foi alterado.
    timeout /t 3 >nul
    exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop'); $m=Join-Path ([Environment]::GetFolderPath('Programs')) 'J.A.R.V.I.S';" ^
  "foreach($p in @((Join-Path $d 'Jarvis.lnk'))){ if(Test-Path $p){ Remove-Item $p -Force; Write-Host ('Removido: '+$p) } };" ^
  "if(Test-Path $m){ Remove-Item $m -Recurse -Force; Write-Host ('Removido: '+$m) };" ^
  "Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'JarvisAssistant' -ErrorAction SilentlyContinue"
echo.
echo Pronto. Seus dados continuam em: %~dp0
echo Para reinstalar os atalhos: de dois cliques em Jarvis.exe ou rode instalar_atalhos.ps1
echo.
pause
