# ==============================================================================
# J.A.R.V.I.S. — Instalador Oficial Standalone (Ollama + Gemini + Claude Code)
# Créditos: Ken Kobayashi (https://github.com/six01010101010101)
# ==============================================================================
#Requires -Version 5.1
param(
    [switch]$PularOllama,
    [switch]$PularClaude
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  J.A.R.V.I.S. Standalone — Instalador ADM Completo" -ForegroundColor Cyan
Write-Host "  Autor: Ken Kobayashi (github.com/six01010101010101)" -ForegroundColor DarkGray
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Python + Ambiente Virtual (.venv)
Write-Host "`n[1/5] Preparando Python e ambiente virtual (.venv)..." -ForegroundColor Yellow
$Py = Get-Command python -ErrorAction SilentlyContinue
if (-not $Py) {
    Write-Host "Python não encontrado. Instalando Python 3.12 via winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
}
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
    python -m venv "$Root\.venv"
}
& "$Root\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$Root\.venv\Scripts\python.exe" -m pip install -r "$Root\requirements.txt" pypdf --quiet
Write-Host "Dependências Python instaladas com sucesso." -ForegroundColor Green

# 2. Ollama Local (cérebro rápido sub-1s na máquina do usuário)
if (-not $PularOllama) {
    Write-Host "`n[2/5] Configurando Ollama local (llama3.2:3b)..." -ForegroundColor Yellow
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        Write-Host "Instalando Ollama via winget..." -ForegroundColor Yellow
        winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
    }
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
        Write-Host "Baixando modelo rápido llama3.2:3b..." -ForegroundColor Cyan
        ollama pull llama3.2:3b
    } else {
        Write-Host "Abra um novo terminal após a instalação e rode: ollama pull llama3.2:3b" -ForegroundColor DarkYellow
    }
}

# 3. Claude Code (login com a própria conta do usuário)
if (-not $PularClaude) {
    Write-Host "`n[3/5] Verificando Claude Code CLI..." -ForegroundColor Yellow
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
        if (Get-Command npm -ErrorAction SilentlyContinue) {
            npm install -g @anthropic-ai/claude-code
        } else {
            Write-Host "Node.js/npm não encontrado. Instale Node.js LTS e rode: npm install -g @anthropic-ai/claude-code" -ForegroundColor DarkYellow
        }
    }
    if (Get-Command claude -ErrorAction SilentlyContinue) {
        Write-Host "Claude Code disponível! Faça login com sua conta executando: claude login" -ForegroundColor Green
    }
}

# 4. Arquivo .env (Gemini + opcional Supabase/ElevenLabs) e Conector do Escritório Virtual
Write-Host "`n[4/5] Preparando .env local e conector opcional do Escritório Virtual..." -ForegroundColor Yellow
if (-not (Test-Path "$Root\.env") -and (Test-Path "$Root\.env.example")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Write-Host "Arquivo .env criado a partir do .env.example." -ForegroundColor Green
}
$chaveGemini = Read-Host "Cole sua GEMINI_API_KEY (opcional — Enter para configurar depois no .env)"
if ($chaveGemini -and (Test-Path "$Root\.env")) {
    $conteudo = Get-Content "$Root\.env" -Raw
    if ($conteudo -match "(?m)^GEMINI_API_KEY=") {
        $conteudo = $conteudo -replace "(?m)^GEMINI_API_KEY=.*$", "GEMINI_API_KEY=$chaveGemini"
    } else {
        $conteudo += "`nGEMINI_API_KEY=$chaveGemini`n"
    }
    Set-Content -Path "$Root\.env" -Value $conteudo -Encoding UTF8
    Write-Host "GEMINI_API_KEY salva apenas no seu .env local." -ForegroundColor Green
}

# 5. Concluir e ensinar como ligar o próprio Escritório Virtual
Write-Host "`n[5/5] Tudo pronto!" -ForegroundColor Green
Write-Host " - Para abrir o J.A.R.V.I.S.: clique em INICIAR_JARVIS.bat" -ForegroundColor White
Write-Host " - Para integrar o SEU Escritório Virtual (opcional): renomeie config.escritorio.example.json para config.escritorio.json e coloque ativo=true." -ForegroundColor White
Write-Host " - Para ativar o login do Claude Code com sua conta: rode 'claude login' no terminal." -ForegroundColor White
Write-Host " - Créditos originais: Ken Kobayashi — https://github.com/six01010101010101" -ForegroundColor Cyan
