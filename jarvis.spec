# -*- mode: python ; coding: utf-8 -*-
"""Spec do PyInstaller para gerar o Jarvis.exe (pasta dist/Jarvis/).

BUILD SOMENTE NO WINDOWS: rode CRIAR-JARVIS-EXE.bat nesta pasta.
Este arquivo nao foi compilado nem testado em Linux - a geracao do .exe
precisa ser feita e conferida no PC Windows do Ken.

Decisoes desta spec:
- One-folder (dist/Jarvis/Jarvis.exe + dependencias ao lado): abre mais
  rapido e e mais facil de depurar do que one-file.
- Windowed (console=False): o Jarvis e um app de janela/voz. Para depurar,
  mude console para True e gere de novo - os logs aparecem no console.
- Dados incluidos: assets/, jarvis_sounds/, web/ (HUD), .env.example e o
  banco jarvis_memory.db inicial. ATENCAO: num build congelado, arquivos
  gravaveis (.env, banco) ao lado do .exe funcionam na pasta dist/; nao
  mova o .exe sozinho para Arquivos de Programas sem levar a pasta junto.
"""

from pathlib import Path

root = Path(SPECPATH)

datas = [
    (str(root / "assets"), "assets"),
    (str(root / "jarvis_sounds"), "jarvis_sounds"),
    (str(root / "web"), "web"),
    (str(root / ".env.example"), "."),
    (str(root / "jarvis_memory.db"), "."),
]

hiddenimports = [
    "pyttsx3.drivers.sapi5",
    "speech_recognition",
    "edge_tts",
    "google.genai",
]

a = Analysis(
    [str(root / "run_jarvis.py")],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jarvis",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    # Para usar um icone: converta assets/jarvisImg.png para .ico e
    # descomente a linha abaixo apontando para o arquivo.
    # icon=str(root / "assets" / "jarvis.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Jarvis",
)
