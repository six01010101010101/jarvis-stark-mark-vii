# Aplica a atualização preparada pelo Jarvis (pasta atualizacao_pendente).
# Uso: powershell -ExecutionPolicy Bypass -File aplicar_atualizacao.ps1 [-AguardarSegundos 60]
# - Copia os arquivos novos por cima da instalação, PRESERVANDO os itens da
#   lista "preserve" do marcador (.env, jarvis_memory.db, configuracoes.json, .venv).
# - Antes de trocar, copia os arquivos atuais para backup-pre-update.
# - Ao final, reabre o Jarvis pelo abrir_jarvis.ps1 (se existir).
param(
    [int]$AguardarSegundos = 60
)

$ErrorActionPreference = "Stop"
$Raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$Staging = Join-Path $Raiz "atualizacao_pendente"
$Marcador = Join-Path $Staging "update_pendente.json"
$Backup = Join-Path $Raiz "backup-pre-update"

if (-not (Test-Path $Marcador)) {
    Write-Host "Nenhuma atualização preparada foi encontrada."
    exit 0
}

$Info = Get-Content $Marcador -Raw -Encoding UTF8 | ConvertFrom-Json
$Origem = $Info.files_dir
$Preservar = @($Info.preserve)
if (-not (Test-Path $Origem)) {
    Write-Host "A pasta de arquivos da atualização não existe mais: $Origem"
    exit 1
}

Write-Host "Aplicando a atualização para a versão $($Info.version)..."

# Espera o Jarvis fechar (o processo pythonw/python some) antes de trocar arquivos.
$limite = (Get-Date).AddSeconds($AguardarSegundos)
while ((Get-Date) -lt $limite) {
    $proc = Get-Process -Name "pythonw", "python" -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like "$Raiz*" }
    if (-not $proc) { break }
    Start-Sleep -Seconds 2
}

# Se o zip tiver uma única pasta-raiz (ex.: Jarvis-Programa), entra nela.
$Itens = Get-ChildItem $Origem
if ($Itens.Count -eq 1 -and $Itens[0].PSIsContainer -and -not (Test-Path (Join-Path $Origem "jarvis"))) {
    $Origem = $Itens[0].FullName
}

# Backup da versão atual (só dos itens que serão substituídos).
if (Test-Path $Backup) { Remove-Item $Backup -Recurse -Force }
New-Item -ItemType Directory -Path $Backup | Out-Null
Get-ChildItem $Origem | ForEach-Object {
    $nome = $_.Name
    if ($Preservar -contains $nome) { return }
    $atual = Join-Path $Raiz $nome
    if (Test-Path $atual) {
        Copy-Item $atual -Destination $Backup -Recurse -Force
    }
}

# Copia os arquivos novos, pulando os itens preservados e as pastas internas.
Get-ChildItem $Origem | ForEach-Object {
    $nome = $_.Name
    if ($Preservar -contains $nome) { return }
    if ($nome -in @("atualizacao_pendente", "backup-pre-update")) { return }
    Copy-Item $_.FullName -Destination $Raiz -Recurse -Force
}

Remove-Item $Staging -Recurse -Force
Write-Host "Atualização aplicada. Versão anterior salva em: $Backup"

# Reabre o Jarvis.
$Abrir = Join-Path $Raiz "abrir_jarvis.ps1"
$Clique = Join-Path $Raiz "CLIQUE-PARA-ABRIR-O-JARVIS.bat"
if (Test-Path $Abrir) {
    Start-Process powershell -ArgumentList "-ExecutionPolicy Bypass -File `"$Abrir`"" -WorkingDirectory $Raiz
} elseif (Test-Path $Clique) {
    Start-Process $Clique -WorkingDirectory $Raiz
}
