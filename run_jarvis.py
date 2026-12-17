"""Ponto de entrada para o executavel (PyInstaller) - equivale a `python -m jarvis`.

NAO e usado no dia a dia (quem abre o Jarvis e o CLIQUE-PARA-ABRIR-O-JARVIS.bat);
ele existe para o jarvis.spec ter um script inicial simples para congelar.
"""

from jarvis.services.zip_extractor import extract_uploaded_zips
from jarvis.app import main

if __name__ == "__main__":
    try:
        extract_uploaded_zips()
    except Exception:
        pass
    main()
