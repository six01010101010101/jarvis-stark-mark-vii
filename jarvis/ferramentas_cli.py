"""Ferramentas do Jarvis para o cérebro Claude Code (v1.7.0).

O Claude chama pelo terminal e recebe uma frase pronta para falar:
    python ferramentas_cli.py mercado "dólar e ibovespa"
    python ferramentas_cli.py leads
    python ferramentas_cli.py conselho "pergunta completa"
    python ferramentas_cli.py servicos
    python ferramentas_cli.py memoria "texto sem segredos"
    python ferramentas_cli.py agencia-pesquisa "tema"
    python ferramentas_cli.py checar "texto de anúncio"
Nunca imprime chaves: elas são lidas do .env só dentro deste processo.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

AGENCIA = "http://127.0.0.1:5680"


def _carregar_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env", override=False)
    except Exception:
        pass

def _post(url: str, corpo: dict, timeout: float = 60) -> dict:
    req = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")

def _vivo(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2.5): return True
    except urllib.error.HTTPError: return True
    except Exception: return False


def mercado(texto: str) -> str:
    from jarvis.services import atalhos
    return atalhos.responder_mercado(texto or "mercado")[0]

def leads() -> str:
    from jarvis.services import atalhos
    return atalhos.responder_leads()[0]

def conselho(pergunta: str) -> str:
    _carregar_env()
    from jarvis.services import conselho as c
    chave = os.getenv("GEMINI_API_KEY", "").strip()
    if chave:
        from jarvis.services.multi_ai_supplier import MultiAISupplierOrchestrator
        fornecedor = MultiAISupplierOrchestrator(api_key=chave)
        c.configurar(gemini=lambda q, s: fornecedor.query_knowledge(q, system_instruction=s))
    r = c.consultar(pergunta)
    if not r["texto"]:
        return "Nenhuma IA do conselho respondeu agora."
    return f"Conselho ({', '.join(x['nome'] for x in r['respostas'] if x['ok'])}; síntese por {r['sintese_por']}): {r['texto']}"


def servicos() -> str:
    alvos = {"n8n": "http://127.0.0.1:5678/healthz", "Agência": f"{AGENCIA}/health", "Hub de IA": "http://127.0.0.1:4000/health",
             "Ollama": "http://127.0.0.1:11434/api/tags", "Open WebUI": "http://127.0.0.1:3000", "Escritório virtual": "http://127.0.0.1:3100"}
    de_pe = [n for n, u in alvos.items() if _vivo(u)]
    fora = [n for n in alvos if n not in de_pe]
    return f"No ar: {', '.join(de_pe) or 'nenhum'}." + (f" Fora do ar: {', '.join(fora)}." if fora else "")


def memoria(texto: str) -> str:
    from jarvis.services.shared_memory import register_shared_memory
    return str(register_shared_memory(texto, "jarvis") or "Anotado na memória compartilhada.")


AGENCIA_PASTA = RAIZ.parent / "Agencia"
FORMATOS = {"quadrado": (1024, 1024), "vertical": (768, 1344), "horizontal": (1344, 768)}


def _liberar_vram_ollama() -> None:
    """A RTX 4060 é dividida: descarrega o modelo do Ollama antes de gerar a imagem."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as r:
            carregados = [m["name"] for m in json.load(r).get("models", [])]
        for nome in carregados:
            _post("http://127.0.0.1:11434/api/generate", {"model": nome, "keep_alive": 0}, 20)
    except Exception:
        pass


def imagem(texto: str) -> str:
    """'descrição [quadrado|vertical|horizontal]' -> PNG na pasta de arquivos do Jarvis (placa de vídeo, grátis)."""
    import subprocess
    from datetime import datetime
    palavras = texto.split()
    formato = palavras[-1].lower() if palavras and palavras[-1].lower() in FORMATOS else "quadrado"
    descricao = " ".join(palavras[:-1]) if formato != "quadrado" or (palavras and palavras[-1].lower() == "quadrado") else texto
    py = AGENCIA_PASTA / ".venv" / "Scripts" / "python.exe"
    gerador = AGENCIA_PASTA / "imagem_local.py"
    if not (py.exists() and gerador.exists()):
        return "O gerador de imagens da Agência não está instalado neste PC."
    pasta = RAIZ / "cerebro" / "arquivos"
    pasta.mkdir(parents=True, exist_ok=True)
    saida = pasta / f"imagem-{datetime.now():%Y%m%d-%H%M%S}.png"
    largura, altura = FORMATOS[formato]
    pedidos = pasta.parent / ".estado" / f"pedido-imagem-{saida.stem}.json"
    pedidos.parent.mkdir(parents=True, exist_ok=True)
    pedidos.write_text(json.dumps([{"prompt": descricao, "largura": largura, "altura": altura, "saida": str(saida)}],
                                  ensure_ascii=False), encoding="utf-8")
    _liberar_vram_ollama()
    try:
        r = subprocess.run([str(py), str(gerador), str(pedidos)], cwd=str(AGENCIA_PASTA), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "Não consegui gerar a imagem agora (a placa de vídeo demorou demais)."
    except OSError:
        return "Não consegui gerar a imagem agora (o gerador de imagens da Agência não abriu)."
    finally:
        try:
            pedidos.unlink()
        except OSError:
            pass
    if saida.exists():
        return f"Imagem salva: {saida.name} (na pasta {pasta})."
    return "Não consegui gerar a imagem agora" + (" (a placa de vídeo não respondeu)." if r.returncode else ".")


def agencia_pesquisa(tema: str) -> str:
    return json.dumps(_post(f"{AGENCIA}/pesquisa", {"tema": tema}, timeout=120), ensure_ascii=False)[:2500]


def checar(texto: str) -> str:
    return json.dumps(_post(f"{AGENCIA}/checar-regras", {"texto": texto}, timeout=60), ensure_ascii=False)[:1500]


def briefing(texto: str) -> str:
    from jarvis.database.connection import DatabaseConnection
    from jarvis.repositories.briefing_repository import BriefingRepository
    from jarvis.repositories.memory_repository import MemoryRepository
    from jarvis.services import briefing_parser as parser
    from jarvis.services.daily_briefing import DailyBriefingService
    db = DatabaseConnection()
    svc = DailyBriefingService(BriefingRepository(db.get_connection()), memory=MemoryRepository(db))
    low = (texto or "").lower()
    if any(k in low for k in ("pagamento", "vence", "conta")):
        return svc.summarize_payments()[0]
    if any(k in low for k in ("projeto", "etc", "squad")):
        return svc.summarize_projects()[0]
    target = parser.parse_target_date(texto or "hoje")
    if any(k in low for k in ("agenda", "amanh", "livre", "reservado", "reuni")):
        return svc.summarize_agenda(target, include_free_slots=True)[0]
    return svc.build_full_briefing(target)[0]


def viagem(texto: str) -> str:
    from jarvis.travel.cli_runner import run_travel_cli
    return run_travel_cli(texto)

def ambiente(texto: str) -> str:
    from jarvis.workspace.cli_runner import run_workspace_cli
    return run_workspace_cli(texto)

def qa(_texto: str = "") -> str:
    from jarvis.qa.suite_service import QASuiteService
    return QASuiteService().run_all().spoken_summary

def biblioteca(texto: str = "") -> str:
    from jarvis.library.library_service import LibraryService
    svc = LibraryService(use_ollama_study=False)
    if not (texto or "").strip() or texto.strip().lower() in ("listar", "catalogo", "livros"):
        return svc.summarize_catalog()
    hits = svc.search(texto, limit=3)
    return " | ".join(f"{h.title} ({h.author}): {h.excerpt[:200]}" for h in hits) if hits else svc.summarize_catalog()

def navegadores(texto: str = "") -> str:
    from jarvis.browsers.profiles_client import BrowserProfilesClient, format_profiles_summary, format_status_summary
    cli = BrowserProfilesClient()
    low = (texto or "").strip().lower()
    if any(k in low for k in ("lista", "perfil", "perfis")):
        return format_profiles_summary(cli.list_profiles())[0]
    return format_status_summary(cli.status())

def ecossistema(texto: str = "") -> str:
    from jarvis.ecosystem.ecosystem_hub import EcosystemHub
    return EcosystemHub().status_geral().text

COMANDOS = {"mercado": mercado, "leads": leads, "conselho": conselho, "servicos": servicos, "memoria": memoria,
            "agencia-pesquisa": agencia_pesquisa, "checar": checar, "imagem": imagem, "briefing": briefing, "viagem": viagem, "ambiente": ambiente, "qa": qa, "biblioteca": biblioteca, "navegadores": navegadores, "ecossistema": ecossistema}


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in COMANDOS:
        print("Use: " + " | ".join(COMANDOS))
        return 2
    funcao = COMANDOS[argv[1]]
    texto = " ".join(argv[2:]).strip()
    try:
        saida = funcao(texto) if funcao.__code__.co_argcount else funcao()
    except Exception as exc:
        print(f"Falhou: {type(exc).__name__}.")
        return 1
    print(saida)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv))
