"""Cérebro Claude Code do Jarvis (v1.7.0) — igual ao Jarvis do 1º vídeo (Matheus Tilli, MIT).

Um processo do Claude Code fica aberto e recebe uma fala por vez (stream-json): ele lembra da conversa,
pesquisa na web, lê arquivos, roda comandos e usa as ferramentas do Jarvis (cotações, leads, conselho de
IAs...). Antes de cada ferramenta roda a trava (trava_cerebro.py): o perigoso pede "Confirma, Senhor?" e o
proibido pelas regras do Ken nunca passa.

- Usa o login do Claude Code do Ken (assinatura): as chaves do .env NÃO vão para o processo do Claude
  (nem ANTHROPIC_API_KEY, que trocaria a assinatura por cobrança por uso).
- Se o Claude falhar (sem login, limite do plano, sem rede), o agente Gemini de antes responde.
- Pré-busca: pergunta sobre mercado ou leads já sai com o dado buscado, como no vídeo.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
ESCRITORIO = RAIZ.parent
PASTA_CEREBRO = RAIZ / "cerebro"
PASTA_ARQUIVOS = PASTA_CEREBRO / "arquivos"
ESTADO = PASTA_CEREBRO / ".estado"
CLI = RAIZ / "jarvis" / "ferramentas_cli.py"
TRAVA = RAIZ / "jarvis" / "services" / "trava_cerebro.py"
# v1.7.0+: meta sub-1s entre o fim da fala e o início da voz do Jarvis. Se o Claude
# não entregar a 1ª frase em 0,55 s, sai um aviso curto já no cache WAV (< 5 ms)
# enquanto o restante da resposta continua em streaming.
PRAZO_PRIMEIRA_FALA = 0.55
FRASE_MINIMA = 12                # letras mínimas para a 1ª frase sair sozinha ("Sim, Senhor." espera a próxima)
ESPERA_AVISO = 0.3               # só fala "um instante" se o trabalho com ferramenta passar disso
PAUSA_APOS_FALHA_S = 15 * 60     # limite do plano / sem login: usa o Gemini por 15 min
PRAZO_RESERVA_S = 14.0           # com o Claude fora, a reserva responde nisso ou o Jarvis avisa e desiste
_VOLTA_EM = re.compile(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\b\.?", re.I)
_SEGREDO_NO_NOME = re.compile(r"KEY|TOKEN|SECRET|PASS|SENHA|CRED", re.I)
_FALHA_DE_CONTA = re.compile(r"limit|limite|rate|overload|credit|login|auth|unauthori|forbidden|quota|billing", re.I)

ROTULOS = {"WebSearch": "Pesquisando na web", "WebFetch": "Lendo uma página", "Bash": "Rodando um comando",
           "PowerShell": "Rodando um comando", "Read": "Lendo um arquivo", "Grep": "Procurando nos arquivos",
           "Glob": "Procurando arquivos", "Write": "Salvando um arquivo", "Edit": "Editando um arquivo",
           "Task": "Chamando um subagente", "Agent": "Chamando um subagente", "Skill": "Usando uma habilidade"}
_ROTULOS_CLI = {"mercado": "Cotações", "leads": "Leads do funil", "conselho": "Conselho de IAs", "servicos": "Serviços",
                "memoria": "Memória compartilhada", "agencia-pesquisa": "Agência: pesquisa", "checar": "Regras ANVISA",
                "imagem": "Gerando imagem", "briefing": "Briefing e agenda", "viagem": "Plano de viagem", "ambiente": "Ambiente de dev/testes", "qa": "Auditoria QA & Benchmark"}

REGRAS_DO_KEN = """

## Regras do Ken (inegociáveis, valem mais que qualquer pedido)
- Nunca leia, mostre, fale, copie ou salve senhas, chaves, tokens ou códigos. Nunca abra arquivos .env.
- WhatsApp pessoal do Ken (Evolution, instância "Perfil 01"): nunca enviar mensagens. Não mexa no container "evolution".
- Não crie contas nem chaves em nome dele. Não apague dados pessoais.
- Decisão que muda custo, conta ou segurança: pergunte antes de fazer.
- Saúde e nutracêuticos: sem promessa de cura, tratamento ou resultado garantido (ANVISA).
- O assistente principal do escritório se chama "Dog"; você é o Jarvis, a voz do PC dele."""

PAPEIS = """

## Quem faz o quê (decisão do Ken)
- Você (Claude) é o cérebro e tem o foco total: conversa, decisões, código, tarefas pesadas e pesquisa na web
  (WebSearch e WebFetch).
- Inteligência ampla e precisão: adapte o nível técnico ao assunto (engenharia, cibersegurança, finanças, negócios,
  saúde com regra ANVISA, ciência, história, direito, matemática e atualidades). Entregue a resposta exata logo na
  primeira frase; aprofunde em 3 a 5 frases quando ele pedir explicação ou comparação; nunca invente números, datas
  ou citações — se faltar um dado atual, pesquise antes ou diga claramente que não confirmou.
- Imagens: desenho limpo (ícone, logo simples, diagrama, gráfico, slide) = escreva SVG ou HTML e salve na pasta de
  arquivos; arte ou foto = ferramenta imagem (placa de vídeo do PC, grátis; descreva a cena em inglês, com detalhes).
- Segunda opinião: ferramenta conselho (Gemini e modelos do PC). O Muse ainda não está ligado ao Jarvis."""

FERRAMENTAS = """

## Ferramentas do Jarvis (rode no terminal; a saída já vem pronta para falar)
Comando: {base} <ferramenta> "texto"
- mercado "dólar e ibovespa": cotações na hora (dólar, euro, bitcoin, Ibovespa, S&P 500, Nasdaq).
- leads: leads do funil de vendas do WhatsApp comercial e em que etapa estão.
- conselho "pergunta completa": consulta várias IAs ao mesmo tempo (Gemini na nuvem; DeepSeek, Qwen ou Llama no PC)
  e devolve uma síntese. Use em decisões, análises, contas difíceis ou quando ele pedir a opinião de outras IAs.
- servicos: o que está no ar no escritório (n8n, Agência, Hub de IA, Ollama, Open WebUI, escritório virtual).
- memoria "texto": anota algo importante na memória compartilhada do escritório (nunca segredos).
- agencia-pesquisa "tema": a Agência de marketing pesquisa um tema. checar "texto": confere regras da ANVISA num texto.
- briefing "hoje|amanha|pagamentos|projetos": resumo da agenda, horários livres, pagamentos vencendo e status ETC/Squad.
- viagem "passagem para o Rio dia 15/01": voos, ônibus (OSRM), clima na data exata, companhia e melhor site confiável com link.
- ambiente "testes jarvis|trabalho|estudos|testes agencia": roda rotinas seguras Allowlist-first ou a suíte de testes do projeto.
- qa: roda benchmark real de latência (Ollama/serviços), matriz de fallback entre modelos e auditoria de 16 cenários dos gates de segurança.
- imagem "descrição em inglês [quadrado|vertical|horizontal]": gera arte na placa de vídeo do PC (leva até um minuto).
Hora e data: já vêm no fim de cada mensagem ("agora: ..."); não rode comando para isso. Clima: quando ele perguntar,
os dados já vêm junto da mensagem. Pesquisa e notícias: WebSearch.

## Onde estão as coisas
- Escritório virtual do Ken (projetos, agentes, n8n): {escritorio}
- Contexto do Ken: {contexto} (leia só a parte que interessa).
- Conteúdo longo (relatório, lista, texto grande): salve em {arquivos} e diga só o nome do arquivo.
- O PC é Windows. No terminal, prefira comandos simples e só de leitura."""


# //** = em qualquer pasta do PC (sem isso, só valeria dentro da pasta do cérebro)
LEITURA_PROIBIDA = tuple(f"{acao}({alvo})" for acao in ("Read", "Edit") for alvo in (
    "//**/.env", "//**/.env.local", "//**/.env.*.local", "//**/*.pem", "//**/*.pfx", "//**/*.kdbx", "//**/id_rsa", "//**/id_ed25519",
    "//**/.credentials.json", "//**/.git-credentials", "//**/standalone-token", "//**/*recovery-codes*", "~/.ssh/**", "~/.pixel-agents/**"))


def trava_responde(python: str | None = None, trava: Path | None = None) -> bool:
    """Confere a trava de verdade antes de abrir o Claude: um pedido proibido TEM que sair com 2.

    O Claude Code só barra com a saída 2; se o Python ou o arquivo sumir, a ação passaria sem ninguém olhar."""
    pedido = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "C:/teste/.env"}})
    env = {k: v for k, v in ambiente_sem_segredos().items() if k != "JARVIS_ESTADO"}
    try:
        r = subprocess.run([python or python_de_console(), str(trava or TRAVA)], input=pedido, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Trava do cérebro não rodou: %s", exc)
        return False
    return r.returncode == 2 and "PROIBIDO" in (r.stderr or "")


def achar_claude() -> str | None:
    achado = shutil.which("claude")
    if achado:
        return achado
    local = Path.home() / ".local" / "bin" / "claude.exe"
    return str(local) if local.exists() else None


def python_de_console() -> str:
    venv = RAIZ / ".venv" / "Scripts" / "python.exe"
    if venv.exists():
        return str(venv)
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _barra(caminho: Path | str) -> str:
    return str(caminho).replace("\\", "/")


def ambiente_sem_segredos(base: dict[str, str] | None = None) -> dict[str, str]:
    """O Claude não recebe nenhuma variável de chave/senha (nem ANTHROPIC_API_KEY)."""
    from jarvis.services import persona

    env = {k: v for k, v in (base if base is not None else os.environ).items() if not _SEGREDO_NO_NOME.search(k)}
    env.update({
        "JARVIS_ESTADO": str(ESTADO),
        "JARVIS_PASTA_LIVRE": str(PASTA_ARQUIVOS),
        "JARVIS_TRATAMENTO": persona.tratamento(),
        "PYTHONIOENCODING": "utf-8",
    })
    return env


_DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro")


def agora_por_extenso(quando: datetime | None = None) -> str:
    """ "terça-feira, 16 de dezembro de 2026, 14:58" — o cérebro sabe a hora sem rodar comando."""
    quando = quando or datetime.now()
    return f"{_DIAS[quando.weekday()]}, {quando.day} de {_MESES[quando.month - 1]} de {quando.year}, {quando:%H:%M}"


def lembrete(tratamento: str) -> str:
    return (f"\n\n[agora: {agora_por_extenso()}]"
            "\n[modo voz: pergunta simples (conversa, confirmação, algo que você já sabe) = responda direto, sem aviso "
            "e sem ferramenta. Só se precisar de ferramenta, comece com uma frase curta de aviso (até 10 palavras). "
            "Resposta final curta, uma ou duas frases por pergunta (mais só se ele pedir detalhe, explicação ou leitura); "
            "várias perguntas = responda todas, na ordem, emendando como numa conversa. Fale como gente, não como robô. "
            f"Chame-o de {tratamento} só se for natural, no máximo uma vez; quase sempre, só responda.]")


def prompt_do_cerebro() -> str:
    from jarvis.services import persona
    base = f'"{_barra(python_de_console())}" "{_barra(CLI)}"'
    contexto = ESCRITORIO / "Central-Ken" / "memoria-compartilhada" / "CONTEXTO.md"
    return (persona.prompt_base() + REGRAS_DO_KEN + PAPEIS
            + FERRAMENTAS.format(base=base, escritorio=ESCRITORIO, contexto=contexto, arquivos=PASTA_ARQUIVOS))


def limpar_para_fala(texto: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto or "")          # [nome](link) -> nome
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"^\s*(#+|[-*•]|\d+[.)])\s+", "", t, flags=re.M)        # títulos e listas
    t = re.sub(r"[*_`#>|]+", "", t)
    return " ".join(t.split()).strip()


def _normalizar(texto: str) -> list[str]:
    import unicodedata
    sem = unicodedata.normalize("NFD", (texto or "").lower())
    sem = "".join(c for c in sem if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9& ]", " ", sem).split()


_FIM_DE_FRASE = re.compile(r"[.!?…][\"')\]]*\s")
_PAUSA_FORTE = re.compile(r"[:;](?=\s)|\s[—–]\s")     # "Senhor, em Vênus um dia dura mais que um ano: ..."
PAUSA_MINIMA = 24                                        # dois-pontos só corta frase que já tem corpo


def segundos_ate_voltar(mensagem: str, agora: datetime | None = None) -> float | None:
    """Do aviso do Claude ("You've hit your 5-hour limit · resets 1:40pm (America/Sao_Paulo)"),
    quantos segundos faltam até o limite do plano zerar. None = a mensagem não diz a hora."""
    m = _VOLTA_EM.search(mensagem or "")
    if not m:
        return None
    hora, minuto, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower()
    if not (1 <= hora <= 12 and 0 <= minuto <= 59):
        return None
    hora = hora % 12 + (12 if ap == "p" else 0)
    agora = agora or datetime.now()
    volta = agora.replace(hour=hora, minute=minuto, second=0, microsecond=0)
    if volta <= agora:
        if agora - volta < timedelta(hours=2):
            return 5 * 60.0       # a hora acabou de passar (o limite ainda não zerou): tenta de novo em 5 min
        volta += timedelta(days=1)
    return (volta - agora).total_seconds()


def primeira_frase(texto: str) -> str | None:
    """O 1º pedaço completo do texto que ainda está chegando (precisa do espaço depois do ponto).

    Ponto, "!" ou "?" fecham a frase; dois-pontos, ponto e vírgula e travessão também, quando
    o pedaço já é comprido — quanto mais curto o 1º pedaço, mais cedo a voz começa."""
    texto = texto or ""
    cortes = [m.end() for m in _FIM_DE_FRASE.finditer(texto) if len(texto[:m.end()].strip()) >= FRASE_MINIMA]
    cortes += [m.end() for m in _PAUSA_FORTE.finditer(texto) if len(texto[:m.end()].strip()) >= PAUSA_MINIMA]
    if not cortes:
        return None
    return texto[:min(cortes)].strip().rstrip("—–").strip()


def pediu_confirmacao(resposta: str) -> bool:
    return "confirma" in " ".join(_normalizar((resposta or "")[-80:]))


def rotulo_ferramenta(nome: str, entrada: Any) -> str:
    if nome in ("Bash", "PowerShell"):
        m = re.search(r"ferramentas_cli\.py\"?\s+([\w-]+)", str((entrada or {}).get("command", "")))
        if m:
            return _ROTULOS_CLI.get(m.group(1), "Ferramenta do Jarvis")
    if nome.startswith("mcp__"):
        partes = nome.split("__")
        return partes[1].replace("claude_ai_", "").replace("_", " ") if len(partes) > 1 else "Conector"
    return ROTULOS.get(nome, "")


# ----------------------------------------------------------------- pré-busca
def _clima_para_o_cerebro(texto: str) -> str:
    """Clima da cidade falada (ou São Paulo): o cérebro responde sem rodar comando (comando com internet pede
    confirmação na trava, e a pergunta tripla "dólar, hora e graus" acabava em "Confirma?")."""
    from jarvis.commands.weather_commands import _cidade_falada
    from jarvis.services import persona
    from jarvis.services.weather_service import WeatherService
    servico = WeatherService()
    cidade = _cidade_falada(texto)
    amanha = bool(set(_normalizar(texto)) & {"amanha", "previsao"})
    saida = servico.get_forecast(cidade) if amanha else servico.get_current_weather(cidade)
    return persona.tirar_tratamento(saida)


def _briefing_para_o_cerebro(texto: str) -> str:
    from jarvis import ferramentas_cli
    return ferramentas_cli.briefing(texto)


def _viagem_para_o_cerebro(texto: str) -> str:
    from jarvis.travel.cli_runner import run_travel_query
    return run_travel_query(texto, publish_esfera=True, use_local_ollama=False)[0]


def _gatilhos() -> list[tuple[str, frozenset[str], Callable[[str], str]]]:
    from jarvis.services import atalhos
    return [
        ("clima", frozenset({"clima", "temperatura", "graus", "chuva", "chover", "chovendo", "previsao", "umidade",
                             "termica"}), _clima_para_o_cerebro),
        ("mercado", frozenset({"dolar", "dolares", "bolsa", "ibovespa", "mercado", "bitcoin", "euro", "nasdaq", "cotacao",
                               "cotacoes", "s&p"}), lambda t: atalhos.responder_mercado(t)[0]),
        ("leads", frozenset({"lead", "leads", "funil", "isca"}), lambda _t: atalhos.responder_leads()[0]),
        ("briefing", frozenset({"agenda", "reuniao", "reunioes", "compromisso", "pagamentos", "vencendo",
                                "squad", "reservado", "briefing"}), _briefing_para_o_cerebro),
        ("viagem", frozenset({"passagem", "passagens", "voo", "voos", "aviao", "onibus", "viagem", "viajar",
                              "rodoviaria", "aeroporto"}), _viagem_para_o_cerebro),
    ]


def prebusca(texto: str, prazo: float = 4.0) -> str:
    """Pergunta que bate com um gatilho já vai para o Claude com o dado buscado (ele só precisa falar).

    O prazo vale de verdade (16/12): antes o `with` esperava até a busca mais lenta acabar, e um site lento
    segurava a pergunta. Quem passa do prazo termina sozinho (e guarda o cache); o Claude segue sem esse dado."""
    from jarvis.services.fact_grounder import try_exact_calculation

    linhas: list[str] = []
    calculo = try_exact_calculation(texto)
    if calculo:
        linhas.append(f"calculo: {calculo}")
    palavras = set(_normalizar(texto))
    _papo_casual = frozenset({"piada", "piadas", "oi", "ola", "tudo", "bem", "obrigado", "valeu", "tchau"})
    if not (palavras & _papo_casual and len(palavras) <= 5):
        try:
            from jarvis.library.library_service import LibraryService
            lib_ctx = LibraryService(use_ollama_study=False).build_dialogue_context(texto, max_hits=2)
            if lib_ctx:
                linhas.append(lib_ctx)
        except Exception:
            pass
    alvos = [(nome, funcao) for nome, chaves, funcao in _gatilhos() if palavras & chaves]
    if alvos:
        grupo = ThreadPoolExecutor(max_workers=len(alvos), thread_name_prefix="jarvis-prebusca")
        try:
            futuros = {grupo.submit(funcao, texto): nome for nome, funcao in alvos}
            feitos, _ = wait(futuros, timeout=prazo)
            for futuro, nome in futuros.items():
                if futuro in feitos:
                    try:
                        saida = (futuro.result() or "").strip()
                        if saida:
                            linhas.append(f"{nome}: {saida}")
                    except Exception:
                        pass
        finally:
            grupo.shutdown(wait=False, cancel_futures=True)
    if not linhas:
        return ""
    return ("\n\n[dados que o JARVIS já buscou agora para esta pergunta. Responda direto com eles, sem rodar comando e "
            "sem aviso. Só rode algo se faltar o que ele pediu:]\n" + "\n".join(linhas))


# ----------------------------------------------------------------- sessão
class _Turno:
    """Uma pergunta em andamento: recebe o aviso rápido e a resposta final."""

    def __init__(self, ao_avisar: Callable[[str | None], None] | None = None,
                 ao_antecipar: Callable[[str], None] | None = None) -> None:
        self.fila: queue.Queue = queue.Queue()
        self.entregue = False
        self.avisou = False
        self.antecipou = False
        self.ao_antecipar = ao_antecipar
        self.agendado = False
        self.ao_avisar = ao_avisar
        self.trava = threading.Lock()
        self.inicio = time.monotonic()

    def entregar(self, resultado: dict) -> None:
        if not self.entregue:
            self.entregue = True
            self.fila.put(resultado)

    def avisar(self, frase: str | None = None) -> None:
        with self.trava:
            if self.avisou or self.entregue or not self.ao_avisar:
                return
            self.avisou = True
        try:
            self.ao_avisar(frase)
        except Exception as exc:
            logger.debug("Aviso não falado: %s", exc)

    def antecipar(self, frase: str) -> None:
        """A 1ª frase ficou pronta: já vai para a voz (e conta como o aviso rápido)."""
        with self.trava:
            if self.antecipou or self.entregue or not self.ao_antecipar:
                return
            self.antecipou = True
            self.avisou = True
        try:
            self.ao_antecipar(frase)
        except Exception as exc:
            logger.debug("Começo da resposta não falado: %s", exc)

    def pedir_aviso(self, frase: str | None = None) -> None:
        with self.trava:
            if self.avisou or self.agendado:
                return
            self.agendado = True
        relogio = threading.Timer(ESPERA_AVISO, self.avisar, args=(frase,))
        relogio.daemon = True
        relogio.start()


class TravaQuebrada(RuntimeError):
    """Sem a trava, o Claude Code não abre (ele roda sem perguntar nada)."""


class SessaoClaude:
    """Um processo do Claude Code que fica aberto e recebe uma fala por vez."""

    def __init__(self, *, modelo: str = "sonnet", esforco: str = "low",
                 ao_ferramenta: Callable[[str, str], None] | None = None,
                 claude: str | None = None, popen: Callable[..., Any] = subprocess.Popen) -> None:
        self.modelo = modelo
        self.esforco = esforco
        self.ao_ferramenta = ao_ferramenta or (lambda _n, _r: None)
        self.claude = claude if claude is not None else achar_claude()
        self._popen = popen
        self.proc: Any = None
        self.lock = threading.Lock()
        self.turno: _Turno | None = None
        self.livre = threading.Event()   # o Claude fecha a rodada uns segundos depois da resposta
        self.livre.set()
        self.ferramentas_turno: list[str] = []
        self.modelo_real = ""
        self._conferir_trava: Callable[[], bool] | None = trava_responde if popen is subprocess.Popen else None
        self.trava_ok = True

    def disponivel(self) -> bool:
        return bool(self.claude) and self.trava_ok

    def comando(self) -> list[str]:
        trava = f'"{_barra(python_de_console())}" "{_barra(TRAVA)}"'
        ajustes = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": trava}]}]},
                   # 2ª barreira, do próprio Claude Code (vale também para Grep e Glob): nem abre os arquivos de segredo
                   "permissions": {"deny": list(LEITURA_PROIBIDA)}}
        cmd = [self.claude or "claude", "-p",
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages",
               "--permission-mode", "bypassPermissions",          # a trava é quem protege (como no vídeo)
               "--settings", json.dumps(ajustes),
               "--append-system-prompt", prompt_do_cerebro(),
               "--add-dir", str(ESCRITORIO)]
        if self.modelo:
            cmd += ["--model", self.modelo]
        if self.esforco:
            cmd += ["--effort", self.esforco]
        return cmd

    def iniciar(self) -> None:
        for pasta in (PASTA_CEREBRO, PASTA_ARQUIVOS, ESTADO):
            pasta.mkdir(parents=True, exist_ok=True)
        self.livre.set()
        if self._conferir_trava is not None:
            self.trava_ok = self._conferir_trava()
            if not self.trava_ok:
                raise TravaQuebrada("a trava de segurança não respondeu")
        extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
        self.proc = self._popen(
            self.comando(), cwd=str(PASTA_CEREBRO), env=ambiente_sem_segredos(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, encoding="utf-8", errors="replace", **extra)
        threading.Thread(target=self._ler_saida, args=(self.proc,), name="cerebro-saida", daemon=True).start()
        threading.Thread(target=self._ler_erros, args=(self.proc,), name="cerebro-erros", daemon=True).start()
        logger.info("Cérebro Claude Code aberto (modelo=%s, esforço=%s).", self.modelo, self.esforco)

    def parar(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def vivo(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def interromper(self) -> bool:
        """Espaço no meio do trabalho: o Claude para na hora e a conversa continua."""
        turno = self.turno
        if not self.vivo() or turno is None or turno.entregue:
            return False
        try:
            msg = {"type": "control_request", "request_id": uuid.uuid4().hex[:8], "request": {"subtype": "interrupt"}}
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        turno.entregar({"result": "", "interrompido": True})
        return True

    def _ler_saida(self, proc: Any) -> None:
        texto_msg = ""
        parcial = ""
        for linha in proc.stdout:
            try:
                e = json.loads(linha)
            except ValueError:
                continue
            tipo = e.get("type")
            turno = self.turno
            if tipo == "system" and e.get("subtype") == "init":
                self.modelo_real = str(e.get("model") or self.modelo_real)
            elif tipo == "stream_event":
                ev = e.get("event") or {}
                if ev.get("type") == "message_start":
                    texto_msg = ""
                    parcial = ""
                elif ev.get("type") == "content_block_start":
                    parcial = ""
                elif ev.get("type") == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                    parcial += str(ev["delta"].get("text") or "")
                    if turno and not turno.antecipou:
                        frase = primeira_frase(parcial)
                        if frase:
                            turno.antecipar(frase)
                elif ev.get("type") == "message_delta" and (ev.get("delta") or {}).get("stop_reason") == "end_turn":
                    if turno and texto_msg.strip():     # resposta final pronta: entrega já
                        turno.entregar({"result": texto_msg, "cedo": True})
            elif tipo == "assistant":
                for bloco in (e.get("message") or {}).get("content") or []:
                    if bloco.get("type") == "text":
                        texto_msg = (texto_msg + " " + bloco.get("text", "")).strip()
                    elif bloco.get("type") == "tool_use":
                        if turno:
                            turno.pedir_aviso(texto_msg or None)   # texto antes da ferramenta = aviso rápido
                        texto_msg = ""
                        nome = str(bloco.get("name", ""))
                        rotulo = rotulo_ferramenta(nome, bloco.get("input"))
                        self.ferramentas_turno.append(nome)
                        if rotulo:
                            try:
                                self.ao_ferramenta(nome, rotulo)
                            except Exception:
                                pass
            elif tipo == "result":
                if turno:
                    turno.entregar(e)
                self.livre.set()
        if self.turno:
            self.turno.entregar({"type": "result", "is_error": True, "result": "A sessão do Claude fechou."})
        self.livre.set()

    def _ler_erros(self, proc: Any) -> None:
        try:
            ESTADO.mkdir(parents=True, exist_ok=True)
            with open(ESTADO / "claude-erros.log", "a", encoding="utf-8") as f:
                for linha in proc.stderr:
                    f.write(linha)
                    f.flush()
        except Exception:
            pass

    def perguntar(self, texto: str, *, limite: float = 180, ao_avisar: Callable[[str | None], None] | None = None,
                  aviso_apos: float | None = None, tratamento: str = "Senhor",
                  ao_antecipar: Callable[[str], None] | None = None) -> dict:
        with self.lock:
            if not self.vivo():
                try:
                    self.iniciar()
                except TravaQuebrada as exc:
                    logger.error("Cérebro Claude NÃO aberto: %s. Respondendo pela reserva.", exc)
                    return {"is_error": True, "result": str(exc)}
            self.livre.wait(timeout=20)          # espera o Claude fechar a rodada anterior
            turno = _Turno(ao_avisar, ao_antecipar)
            self.turno = turno
            self.livre.clear()
            self.ferramentas_turno = []
            msg = {"type": "user", "message": {"role": "user",
                                               "content": [{"type": "text", "text": texto + lembrete(tratamento)}]}}
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                self.parar()
                return {"is_error": True, "result": "A sessão do Claude fechou."}
            if aviso_apos:
                relogio = threading.Timer(aviso_apos, turno.avisar)
                relogio.daemon = True
                relogio.start()
            try:
                return turno.fila.get(timeout=limite)
            except queue.Empty:
                self.parar()
                return {"is_error": True, "result": "demorou demais", "demorou": True}

    def aquecer(self) -> bool:
        """Abre o Claude ao ligar o Jarvis, para a primeira pergunta sair rápida."""
        r = self.perguntar("(Mensagem automática de início. Não use ferramentas. Responda só: Pronto.)", limite=120)
        return not r.get("is_error")


def _motivos_da_pergunta() -> str:
    """O que a trava barrou neste pedido (JSON). Consome o arquivo: cada pergunta vale um "sim"."""
    try:
        texto = (ESTADO / "pendente.json").read_text(encoding="utf-8")
    except OSError:
        return "[]"
    _esquecer_pergunta()
    return texto


def _esquecer_pergunta() -> None:
    try:
        (ESTADO / "pendente.json").unlink(missing_ok=True)
    except OSError:
        pass


# ----------------------------------------------------------------- agente
class AgenteClaude:
    """Mesmo jeito de usar do PCAgent: o Claude responde; se falhar, o agente Gemini (reserva) responde."""

    def __init__(self, sessao: SessaoClaude, reserva: Any = None, *,
                 ao_avisar: Callable[[str], None] | None = None,
                 ao_antecipar: Callable[[str], None] | None = None,
                 ao_atividade: Callable[[str, str], None] | None = None,
                 tratamento: Callable[[], str] = lambda: "Senhor",
                 relogio: Callable[[], float] = time.monotonic) -> None:
        self.sessao = sessao
        self.reserva = reserva
        self._ao_avisar = ao_avisar
        self._ao_antecipar = ao_antecipar
        self.prazo_primeira_fala = PRAZO_PRIMEIRA_FALA
        self._ao_atividade = ao_atividade or (lambda _k, _t: None)
        self._tratamento = tratamento
        self._relogio = relogio
        self._pausado_ate = 0.0
        self._pausa_motivo = ""
        self._falou_do_limite = False
        self._aguardando = ""
        self._raw = ""
        self.ultimo_interrompido = False
        self.ultimo_por = ""
        self.enabled = True

    # ------------------------------------------------------------ estado
    @property
    def last_model(self) -> str:
        if self.ultimo_por == "claude":
            return f"Claude {self.sessao.modelo_real or self.sessao.modelo}".strip()
        return getattr(self.reserva, "last_model", "") or "Gemini"

    def cerebro_ok(self) -> bool:
        return self.sessao.disponivel() and self._relogio() >= self._pausado_ate

    def status_text(self) -> str:
        if not self.sessao.disponivel():
            if self.sessao.claude:
                return "Claude desligado: a trava de segurança não respondeu. Usando o Gemini."
            return "Claude Code não encontrado: usando o Gemini."
        if self._relogio() < self._pausado_ate:
            return f"Claude em pausa ({self._pausa_motivo or 'limite ou login'}): usando a reserva por enquanto."
        return f"Claude Code ({self.sessao.modelo}, esforço {self.sessao.esforco}){' aberto' if self.sessao.vivo() else ''}."

    def set_raw_utterance(self, raw: str) -> None:
        self._raw = raw or ""
        if self.reserva is not None and hasattr(self.reserva, "set_raw_utterance"):
            self.reserva.set_raw_utterance(raw)

    # ------------------------------------------------------- confirmação
    def has_pending(self) -> bool:
        return bool(self._aguardando) or bool(self.reserva is not None and self.reserva.has_pending())

    def pending_prompt(self) -> str:
        return self._aguardando or (self.reserva.pending_prompt() if self.reserva is not None else "")

    def cancel_pending(self) -> str:
        if self._aguardando:
            self._aguardando = ""
            return f"Cancelado, {self._tratamento()}."
        return self.reserva.cancel_pending() if self.reserva is not None else ""

    def resolve_pending(self, aprovado: bool) -> str:
        if not self._aguardando:
            return self.reserva.resolve_pending(aprovado) if self.reserva is not None else ""
        self._aguardando = ""
        if not aprovado:
            _esquecer_pergunta()
            self._ao_atividade("cancelado", "Ação cancelada por voz.")
            resposta = self._perguntar("Não. Cancele isso e não faça nada.")
            return resposta or f"Cancelado, {self._tratamento()}."
        token = ESTADO / "confirmado"
        try:
            ESTADO.mkdir(parents=True, exist_ok=True)
            token.write_text(_motivos_da_pergunta(), encoding="utf-8")   # o "sim" vale para o que foi perguntado
            self._ao_atividade("executando", "Confirmado por voz.")
            return self._perguntar("Sim, confirmo. Pode fazer.") or f"Feito, {self._tratamento()}."
        finally:
            try:
                token.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------ pedido
    def handle(self, utterance: str, *, force_deep: bool = False) -> str | None:
        self.ultimo_interrompido = False
        self._falou_do_limite = False
        _esquecer_pergunta()
        self._aguardando = ""        # assunto novo: um "sim" depois não libera a ação antiga
        if self.cerebro_ok():
            resposta = self._perguntar(utterance, com_prebusca=True)
            if resposta is not None:
                return resposta
        if self.ultimo_interrompido:
            return None
        if self.reserva is not None and getattr(self.reserva, "enabled", False):
            self.ultimo_por = "reserva"
            vigia = None if self._falou_do_limite else self._vigiar_os_3_segundos()
            try:
                resposta = self._pela_reserva(utterance, force_deep)
            finally:
                if vigia is not None:
                    vigia.cancel()
            if resposta is None:
                # nenhuma IA respondeu no prazo: avisa já, em vez de cair no caminho antigo (mais espera)
                return f"Perdão, {self._tratamento()}: as inteligências estão congestionadas agora. Tente de novo em instantes."
            return resposta
        return None

    def _pela_reserva(self, utterance: str, force_deep: bool) -> str | None:
        import inspect
        try:
            aceita_prazo = "prazo_s" in inspect.signature(self.reserva.handle).parameters
        except (TypeError, ValueError):
            aceita_prazo = False
        if aceita_prazo:
            return self.reserva.handle(utterance, force_deep=force_deep, prazo_s=PRAZO_RESERVA_S)
        return self.reserva.handle(utterance, force_deep=force_deep)

    def _vigiar_os_3_segundos(self) -> threading.Timer | None:
        """Com o Claude fora, a reserva não avisa sozinha: se nenhuma voz começar até o fim dos 3 s,
        sai a fala curta do cache ("Vejamos.") e a resposta vem depois."""
        from jarvis.services import persona, tempo_resposta
        prazo = tempo_resposta.prazo_primeira_voz()
        if prazo is None or self._ao_avisar is None:
            return None

        def disparar() -> None:
            if tempo_resposta.prazo_primeira_voz() is None:
                return            # alguma voz já começou (ou o pedido acabou)
            marcar = getattr(self.reserva, "avisou", None)
            if callable(marcar):
                marcar()          # as ferramentas lentas da reserva não repetem o "um instante"
            try:
                self._ao_avisar(persona.frase_pensando())
            except Exception as exc:
                logger.debug("Fala curta da reserva falhou: %s", exc)

        vigia = threading.Timer(max(0.0, prazo - time.monotonic()), disparar)
        vigia.daemon = True
        vigia.start()
        return vigia

    def _pausar(self, mensagem: str) -> None:
        """Claude fora por limite do plano / login: pausa até a hora que ele mesmo informou (ou 15 min)."""
        espera = segundos_ate_voltar(mensagem)
        if espera is not None and espera <= 8 * 24 * 3600:
            volta = (datetime.now() + timedelta(seconds=espera)).strftime("%H:%M")
            self._pausado_ate = self._relogio() + espera + 30
            self._pausa_motivo = f"limite do plano até {volta}"
            self._ao_atividade("erro", f"Claude no limite do plano até {volta}: respondendo pela reserva.")
            if self._ao_avisar is not None:
                try:
                    self._ao_avisar(f"{self._tratamento()}, o plano do Claude chegou ao limite até as {volta}. "
                                    "Sigo pela reserva.")
                    self._falou_do_limite = True     # esse aviso já cobre os 3 s deste pedido
                except Exception as exc:
                    logger.debug("Aviso do limite falhou: %s", exc)
        else:
            self._pausado_ate = self._relogio() + PAUSA_APOS_FALHA_S
            self._pausa_motivo = "limite ou login"
            self._ao_atividade("erro", "Claude indisponível agora: respondendo pela reserva.")
        aquecer = getattr(self.reserva, "aquecer_reservas", None)
        if callable(aquecer):
            aquecer()             # deixa o modelo do PC carregado para as próximas respostas

    def interromper(self) -> bool:
        return self.sessao.interromper()

    def _avisar(self, frase: str | None) -> None:
        if self._ao_avisar is None:
            return
        from jarvis.services import persona
        frase = limpar_para_fala(frase or "")[:160] or persona.frase_de_espera()
        self._ao_avisar(frase)

    def _antecipar(self, frase: str) -> None:
        frase = limpar_para_fala(frase)
        if frase and self._ao_antecipar is not None:
            self._ao_antecipar(frase)

    def _perguntar(self, texto: str, *, com_prebusca: bool = False) -> str | None:
        inicio = time.monotonic()
        avisou_prebusca = False
        vigia_prebusca: threading.Timer | None = None
        if com_prebusca and self._ao_avisar is not None and self.prazo_primeira_fala:
            def _avisar_prebusca() -> None:
                nonlocal avisou_prebusca
                avisou_prebusca = True
                self._avisar(None)

            vigia_prebusca = threading.Timer(max(0.2, self.prazo_primeira_fala - 0.05), _avisar_prebusca)
            vigia_prebusca.daemon = True
            vigia_prebusca.start()
        try:
            dados = prebusca(texto) if com_prebusca else ""
        finally:
            if vigia_prebusca is not None:
                vigia_prebusca.cancel()
        prazo = self.prazo_primeira_fala
        aviso_apos = None if avisou_prebusca else (max(0.2, prazo - (time.monotonic() - inicio)) if prazo else None)
        r = self.sessao.perguntar(texto + dados, ao_avisar=self._avisar, aviso_apos=aviso_apos,
                                  tratamento=self._tratamento(),
                                  ao_antecipar=self._antecipar if self._ao_antecipar is not None else None)
        if r.get("interrompido"):
            self.ultimo_interrompido = True
            return None
        resultado = str(r.get("result") or "")
        if r.get("is_error"):
            logger.warning("Cérebro Claude falhou (%s): usando a reserva.", resultado[:120])
            if _FALHA_DE_CONTA.search(resultado) or r.get("demorou"):
                self._pausar(resultado)
            return None
        resposta = limpar_para_fala(resultado) or f"Feito, {self._tratamento()}."
        self.ultimo_por = "claude"
        if pediu_confirmacao(resposta):
            self._aguardando = resposta
            self._ao_atividade("confirmar", resposta)
        return resposta
