# J.A.R.V.I.S. - Instalacao automatica (primeira vez) + abertura do programa.
# Uso normal: de dois cliques em CLIQUE-PARA-ABRIR-O-JARVIS.bat
# Este script e seguro para rodar quantas vezes quiser:
# - Ja instalado? Ele so abre o Jarvis, rapidinho.
# - Primeira vez? Instala Python (se faltar), cria o ambiente, baixa as
#   dependencias, pede seu nome e a chave gratuita do Gemini e cria o
#   atalho "Jarvis" na Area de Trabalho.
$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

# Atualizacao preparada? Aplica ANTES de abrir (preserva .env, memoria e
# configuracoes; a versao anterior fica em backup-pre-update). Uma falha
# aqui nunca impede o Jarvis de abrir.
if ((Test-Path 'atualizacao_pendente\update_pendente.json') -and (Test-Path 'aplicar_atualizacao.ps1')) {
    try {
        Write-Host 'Aplicando atualizacao do Jarvis...'
        & powershell -ExecutionPolicy Bypass -File 'aplicar_atualizacao.ps1' -AguardarSegundos 5
    } catch {
        Write-Host 'Nao foi possivel aplicar a atualizacao agora; abrindo a versao atual.'
    }
}

function Find-Python {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:ProgramFiles\Python312\python.exe"
    )
    foreach ($path in $candidates) { if (Test-Path $path) { return $path } }
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*WindowsApps*' }
    if ($cmd) { return $cmd.Source }
    return $null
}

function Get-EnvValue([string]$Name) {
    if (-not (Test-Path '.env')) { return '' }
    foreach ($line in Get-Content '.env') {
        if ($line -match "^\s*$Name\s*=\s*(.*)$") { return $Matches[1].Trim() }
    }
    return ''
}

function Set-EnvValue([string]$Name, [string]$Value) {
    $lines = @()
    if (Test-Path '.env') { $lines = @(Get-Content '.env') }
    $found = $false
    $out = foreach ($line in $lines) {
        if ($line -match "^\s*$Name\s*=") { $found = $true; "$Name=$Value" } else { $line }
    }
    if (-not $found) { $out = @($out) + "$Name=$Value" }
    Set-Content -Path '.env' -Value $out -Encoding UTF8
}

Write-Host '============================================================'
Write-Host '  J.A.R.V.I.S. - STARK INDUSTRIES MARK VII'
Write-Host '============================================================'

# --- 1) Python 3.12 ---------------------------------------------------------
$python = Find-Python
if (-not $python) {
    Write-Host 'Python nao encontrado. Instalando o Python 3.12 via winget...'
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    $python = Find-Python
    if (-not $python) { throw 'Nao foi possivel instalar o Python. Instale manualmente em https://www.python.org e tente de novo.' }
}
Write-Host "Python encontrado: $python"

# --- 2) Ambiente virtual (.venv) --------------------------------------------
$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$venvPythonW = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$stamp = Join-Path $PSScriptRoot '.venv\.jarvis-dependencias-ok'
$criouVenv = $false
if (-not (Test-Path $venvPython)) {
    Write-Host 'Primeira vez por aqui: criando o ambiente do Jarvis (.venv)...'
    & $python -m venv .venv
    $criouVenv = $true
}

# --- 3) Dependencias (so na primeira vez ou se o carimbo sumir) -------------
if ($criouVenv -or -not (Test-Path $stamp)) {
    Write-Host 'Instalando as dependencias do Jarvis (isso pode demorar um pouco)...'
    & $venvPython -m pip install --upgrade pip --quiet
    & $venvPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar as dependencias. Confira a internet e tente de novo.' }
    New-Item -ItemType File -Path $stamp -Force | Out-Null
    Write-Host 'Dependencias instaladas.'
}

# --- 4) Configuracao (.env): nome e chave gratuita do Gemini -----------------
if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host 'Arquivo de configuracao (.env) criado.'
}
# Monitoramento/Painel Admin (opcional): preencha SUPABASE_URL e SUPABASE_ANON_KEY no .env com o SEU
# projeto Supabase (veja COMO-CONFIGURAR.md). O Jarvis nao vem conectado ao projeto de ninguem.

$apiKey = Get-EnvValue 'GEMINI_API_KEY'
$userName = Get-EnvValue 'JARVIS_USER_NAME'
if ($apiKey -match 'SUA_CHAVE|COLE_|EXEMPLO|YOUR_') { $apiKey = '' }

if ([string]::IsNullOrWhiteSpace($userName) -or [string]::IsNullOrWhiteSpace($apiKey)) {
    Write-Host ''
    Write-Host 'Configuracao rapida (so na primeira vez):'
    if ([string]::IsNullOrWhiteSpace($userName)) {
        $userName = Read-Host 'Como o Jarvis deve chamar voce? (seu nome)'
        if (-not [string]::IsNullOrWhiteSpace($userName)) { Set-EnvValue 'JARVIS_USER_NAME' $userName.Trim() }
    }
    if ([string]::IsNullOrWhiteSpace($apiKey)) {
        Write-Host 'O Jarvis usa a inteligencia do Google Gemini, com chave GRATUITA:'
        Write-Host 'abra https://aistudio.google.com/apikey no navegador, entre com'
        Write-Host 'sua conta Google, clique em criar chave e cole a chave aqui.'
        $apiKey = Read-Host 'Cole aqui a sua chave do Gemini (GEMINI_API_KEY)'
        if (-not [string]::IsNullOrWhiteSpace($apiKey)) { Set-EnvValue 'GEMINI_API_KEY' $apiKey.Trim() }
    }
}

# --- 5) Atalhos "Jarvis" (Area de Trabalho + Menu Iniciar), com icone ------
# v1.4.0: aponta para o Jarvis.exe (lancador nativo com icone Stark).
try {
    & (Join-Path $PSScriptRoot 'instalar_atalhos.ps1') -Silencioso
} catch {
    Write-Host 'Nao foi possivel criar o atalho da Area de Trabalho (sem problema, o Jarvis vai abrir igual).'
}

# --- 6) Abrir o Jarvis ---------------------------------------------------------
Write-Host 'Iniciando o J.A.R.V.I.S....'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
if (Test-Path $venvPythonW) {
    Start-Process -FilePath $venvPythonW -ArgumentList '-m', 'jarvis' -WorkingDirectory $PSScriptRoot
} else {
    Start-Process -FilePath $venvPython -ArgumentList '-m', 'jarvis' -WorkingDirectory $PSScriptRoot
}
Write-Host 'Jarvis aberto! Ele ja liga o microfone sozinho: e so dizer "Jarvis".'
