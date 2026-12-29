# Teste: abre o Jarvis exatamente como um duplo clique no atalho da Area de Trabalho.
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'
Start-Process -FilePath $lnk
Write-Host "Aberto pelo atalho: $lnk"
