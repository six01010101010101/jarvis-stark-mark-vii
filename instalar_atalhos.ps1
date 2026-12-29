# J.A.R.V.I.S. - cria/atualiza os atalhos "Jarvis" (Area de Trabalho + Menu Iniciar)
# apontando para o Jarvis.exe desta pasta, com o icone Stark.
# Seguro para rodar quantas vezes quiser. NAO mexe em .env, memoria,
# configuracoes nem logs.
param([switch]$Silencioso)
$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$exe = Join-Path $base 'Jarvis.exe'
$icone = Join-Path $base 'assets\jarvis.ico'

if (-not (Test-Path $exe)) {
    # Sem o .exe (pacote antigo): o atalho abre pelo .bat, com o mesmo icone.
    $exe = Join-Path $base 'CLIQUE-PARA-ABRIR-O-JARVIS.bat'
}

$shell = New-Object -ComObject WScript.Shell
$destinos = @(
    [Environment]::GetFolderPath('Desktop'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'J.A.R.V.I.S')
)
foreach ($pasta in $destinos) {
    if (-not (Test-Path $pasta)) { New-Item -ItemType Directory -Path $pasta -Force | Out-Null }
    $lnk = $shell.CreateShortcut((Join-Path $pasta 'Jarvis.lnk'))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $base
    $lnk.Description = 'J.A.R.V.I.S. - Assistente de voz (Stark Industries Mark VII)'
    if (Test-Path $icone) { $lnk.IconLocation = "$icone,0" }
    $lnk.WindowStyle = 1
    $lnk.Save()
    if (-not $Silencioso) { Write-Host "Atalho criado: $(Join-Path $pasta 'Jarvis.lnk')" }
}

# Atalho do desinstalador no Menu Iniciar (remove so os atalhos, nunca os dados).
$desinstalar = Join-Path $base 'DESINSTALAR-JARVIS.bat'
if (Test-Path $desinstalar) {
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'J.A.R.V.I.S'
    $lnk = $shell.CreateShortcut((Join-Path $menu 'Remover atalhos do Jarvis.lnk'))
    $lnk.TargetPath = $desinstalar
    $lnk.WorkingDirectory = $base
    $lnk.Description = 'Remove os atalhos do Jarvis (seus dados ficam guardados)'
    $lnk.Save()
}
