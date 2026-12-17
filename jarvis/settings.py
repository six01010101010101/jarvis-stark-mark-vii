"""Configurações do aplicativo (estilo tela de configurações de jogo/app).

Carrega e salva o arquivo ``configuracoes.json`` na raiz do projeto. O arquivo
é criado a partir dos padrões na primeira execução; valores que o usuário já
mudou NUNCA são sobrescritos — chaves que faltam são completadas com o padrão
e chaves desconhecidas do usuário são preservadas como estão.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SETTINGS_FILENAME = "configuracoes.json"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Estrutura idêntica ao arquivo entregue ao Ken (configuracoes-jarvis.json).
DEFAULT_SETTINGS: dict[str, Any] = {
    "_sobre": "Arquivo de configurações do Jarvis — como as configurações de um jogo/aplicativo. Edite aqui ou pela tela de Configurações dentro do Jarvis. Valores que você mudar aqui são respeitados na próxima abertura e NUNCA são apagados nas atualizações.",
    "atualizacoes": {
        "_endereco_do_manifesto": "Onde o Jarvis procura a versão nova (update.json). Vazio = usa o repositório oficial do projeto no GitHub.",
        "_modo": "automatico = baixa sozinho e aplica ao fechar/reabrir (como jogo); avisar = só avisa e atualiza quando você apertar o botão Atualizar; desligado = nunca procura",
        "canal": "estavel",
        "endereco_do_manifesto": "",
        "intervalo_de_verificacao_horas": 12,
        "manter_na_atualizacao": [".env", "jarvis_memory.db", "configuracoes.json"],
        "modo": "automatico",
        "verificar_ao_abrir": True,
        "_enviar_projeto_ao_github_ao_abrir": "v1.6.0 (segurança): false = o Jarvis NÃO envia mais a pasta para o GitHub sozinho ao abrir. Logs, configurações e bancos nunca vão para o repositório.",
        "enviar_projeto_ao_github_ao_abrir": False,
    },
    "audio_e_microfone": {
        "avisar_se_microfone_sem_sinal": True,
        "ciclo_de_paciencia_segundos": 5,
        "_ciclo_de_paciencia_segundos": "v1.7.0: quantos segundos de silêncio o Jarvis espera você continuar depois de responder (padrão 5; quando ele faz uma pergunta, mais 5). Não conta enquanto alguém fala. Depois disso volta a esperar o 'Jarvis', em silêncio. De 3 a 60.",
        "filtro_de_ambiente": "normal",
        "_filtro_de_ambiente": "v1.7.0: leve, normal ou forte. Descarta barulho curto ou fraco perto do ruído de fundo (bom para microfone de mesa). Se ele deixar de ouvir você, use leve.",
        "ganho_automatico_microfone_baixo": True,
        "mostrar_medidor_de_voz": True,
        "sensibilidade": 3.0,
        "tolerancia_silencio_segundos": 1.2,
        "_tolerancia_silencio_segundos": "Pausa de silêncio que fecha uma frase (0.35 a 2.5 s). 1.2 s tolera a pausa natural entre palavras e a respiração sem cortar a frase nem demorar para responder.",
        "testar_microfone_ao_abrir": True,
        "microfone_indice": None,
        "_microfone_indice": "Compatibilidade: índice da última escolha. Quem manda é o nome abaixo (índice muda ao reiniciar/plugar).",
        "microfone_nome": "",
        "_microfone_nome": "Nome do microfone escolhido por você (ex.: o seu DGM). Ao abrir, o Jarvis volta para ele; vazio = microfone padrão do Windows.",
        "microfone_preferido": "DGM",
        "_microfone_preferido": "v1.4.0: sem escolha salva, o Jarvis abre no primeiro microfone cujo nome contém esta palavra (ex.: DGM), mesmo que o padrão do Windows seja outro. Vazio = usa o padrão do Windows.",
        "deteccao_oferecida": False,
        "_reducao_de_ruido": "v1.6.0: limpa o áudio antes de transcrever (tira ventilador, ar-condicionado, chiado). Força de 0 (leve) a 1 (forte). Filtro de graves corta abaixo dos Hz indicados (0 = desliga).",
        "reducao_de_ruido": True,
        "forca_da_reducao_de_ruido": 0.5,
        "filtro_de_graves_hz": 90,
    },
    "desenvolvedor": {
        "comandos_experimentais": False,
        "modo_desenvolvedor": False,
        "mostrar_fps_do_holograma": False,
        "mostrar_logs_no_terminal": False,
        "nivel_de_log": "INFO",
    },
    "geral": {
        "idioma": "pt-BR",
        "iniciar_com_o_windows": False,
        "iniciar_minimizado": False,
        "nome_do_usuario": "",
        "palavra_de_ativacao": "jarvis",
        "pedir_confirmacao_antes_de_acoes_destrutivas": True,
    },
    "inteligencia_artificial": {
        "ias_pagas_no_conselho": False,
        "_ias_pagas_no_conselho": "v1.7.0: true deixa Claude/DeepSeek na nuvem entrarem no conselho de IAs, SE a chave estiver no .env. Custa dinheiro: só ligue com teto mensal definido.",
        "gemini": {
            "_plano": "auto = o Jarvis detecta sozinho pela API se sua chave é do plano gratuito ou do Pro e libera os recursos do plano detectado. Pode forçar com: gratuito | pro",
            "liberar_recursos_pro_automaticamente": True,
            "modelo_plano_gratuito": "gemini-3.5-flash-lite",
            "modelo_plano_pro": "gemini-3.5-pro",
            "plano": "auto",
            "plano_detectado": "",
            "plano_detectado_em": 0.0,
            "_modelo_forte": "v1.5.0: pedidos difíceis (planejar, analisar, código, explicar a fundo) tentam estes modelos em ordem; sem cota, cai no modelo rápido sozinho.",
            "usar_modelo_forte_no_dificil": True,
            "modelos_para_pedidos_dificeis": ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-3.7-flash", "gemini-3.5-flash"],
        },
        "outras_ias_gratuitas": {
            "_sobre": "O Jarvis usa estas IAs gratuitas como apoio e reserva (quando o Gemini falhar ou acabar a cota). Elas só entram se a chave gratuita correspondente estiver no arquivo .env.",
            "mente_coletiva": {
                "_sobre": "Mente coletiva = consultar várias IAs e combinar as respostas. No gratuito fica desligada para não estourar as cotas; no Pro, liga sozinha.",
                "ativa_no_plano_gratuito": False,
                "ativa_no_plano_pro": True,
            },
            "ordem_de_reserva": ["groq", "openrouter", "deepseek", "huggingface", "mistral"],
            "usar_como_reserva": True,
        },
        "provedor_principal": "gemini",
    },
    "agente": {
        "cerebro": "claude_code",
        "_cerebro": "v1.7.0: claude_code = o Claude Code do PC responde e age (como no Jarvis do 1º vídeo), com a trava de confirmação; gemini = agente antigo. Se o Claude falhar, o Gemini responde.",
        "claude_modelo": "sonnet",
        "claude_esforco": "low",
        "_sobre": "v1.5.0: o Jarvis responde qualquer coisa e age no PC (abrir, procurar, comandos, Docker, GitHub, Claude Code). Ações perigosas (apagar, mover, instalar, encerrar, desligar, push) sempre pedem confirmação.",
        "ativado": True,
        "abrir_escritorio_ao_delegar": True,
        "_reserva": "Quando o Gemini fica sem cota ou sem internet, o agente continua agindo no PC com o Ollama local (grátis, roda no seu computador).",
        "reserva_local_ollama": True,
        "modelo_ollama": "llama3.2:3b",
    },
    "interface": {
        "animacoes": True,
        "cor_de_destaque": "#E0162B",
        "modo": "escuro",
        "mostrar_hud_web": True,
        "tamanho_da_fonte": "normal",
        "tema": "sobrio",
        "_tema": "v1.6.0: identidade sóbria (grafite, papel e verde), igual ao Painel do escritório.",
    },
    "painel_local": {
        "_sobre": "v1.6.0: liga o Jarvis ao Painel Admin do escritório (http://127.0.0.1:5691). Envia status, recebe comandos que você manda pelo Painel (com senha) e soma XP. Só funciona neste PC.",
        "ativo": True,
        "endereco": "http://127.0.0.1:5691",
    },
    "monitoramento": {
        "_sobre": "Painel Admin na nuvem (https://jarvis-painel-admin.onrender.com + Supabase). Já vem LIGADO e pré-conectado ao Supabase do Ken (SUPABASE_URL/SUPABASE_ANON_KEY no .env): o Jarvis envia status/eventos e aceita ajustes/comandos do painel. Para desligar, mude supabase_ativado para false — o Jarvis continua funcionando normal, 100% local.",
        "supabase_ativado": True,
        "_sincronizar_texto_da_conversa": "Se true, o texto do que você fala e das respostas aparece no painel (só você, logado, vê). Se false, o painel mostra só status e eventos sem o conteúdo da conversa.",
        "sincronizar_texto_da_conversa": False,
        "_comandos_remotos_livres": "Segurança (16/12/2026): a chave anon do Supabase é pública, então frases livres vindas da nuvem NÃO são executadas. Da nuvem só valem: verificar atualização, testar/detectar microfone e diagnóstico. Comandos completos: use o Painel Admin local (porta 5690, com senha).",
        "comandos_remotos_livres": False,
        "intervalo_de_envio_segundos": 15,
    },
    "conversa": {
        "_modo_amigo": "true = conversa como amigo (conselho, piada, papo, memória). Pode ser ligado/desligado também pelo Painel Admin.",
        "_paciencia_segundos": "Quanto tempo a conversa fica aberta depois da resposta é 'audio_e_microfone.ciclo_de_paciencia_segundos' (padrão 5 s).",
        "modo_amigo": True,
        "continuar_conversa": "nunca",
        "estilo_de_resposta": "jarvis",
        "_estilo_de_resposta": "v1.7.0: jarvis = assistente do filme falando como gente (curto, natural, educado); amigo = conversa solta com perguntas.",
        "_tratamento": "Como ele te chama (ex.: Chefe, Senhor, Ken). Sai só de vez em quando: no máximo uma vez a cada 3 minutos.",
        "tratamento": "Senhor",
        "_continuar_conversa": "v1.7.0: inteligente = depois de responder espera alguns segundos (mais se fez pergunta) e fecha sozinho; so_quando_pergunta = só continua quando o Jarvis perguntou algo; nunca = todo pedido começa com 'Jarvis'.",
    },
    "privacidade_e_permissoes": {
        "_acesso_total_ao_windows": "Só muda para true quando você apertar 'Permitir acesso total' dentro do Jarvis. Funções que exigem administrador pedem o UAC do Windows.",
        "acesso_total_ao_windows": False,
        "executar_como_administrador": False,
        "gravar_conversas_para_memoria": True,
        "sincronizar_nuvem_supabase": False,
    },
    "versao_do_arquivo": 1,
    "voz_do_jarvis": {
        "perfil": "masculina",
        "responder_em_voz_alta": True,
        "_velocidade": "Palavras por minuto, de 100 a 300 (175 = normal). Vale para a voz neural e para a do Windows.",
        "_estilo": "v1.7.0: variedade Jarvis: grave (padrão), sereno, mordomo, internacional, direto ou natural. Escolher um estilo ajusta voz, tom e velocidade.",
        "estilo": "grave",
        "velocidade": 166,
        "volume": 1.0,
        "_tom_hz": "v1.6.0: tom da voz neural, de -30 (mais grave) a +30 (mais agudo). 0 = natural.",
        "tom_hz": -12,
        "_voz_neural": "v1.6.0: vazio = escolhe pelo perfil. Opções: pt-BR-AntonioNeural, pt-BR-FranciscaNeural, pt-BR-ThalitaMultilingualNeural, pt-PT-DuarteNeural, pt-PT-RaquelNeural.",
        "voz_neural": "pt-BR-AntonioNeural",
        "_leitura_natural": "v1.6.0: lê como gente (sem emojis e markdown; R$ 10,50 vira '10 reais e 50 centavos'; 15% vira '15 por cento').",
        "leitura_natural": True,
        "_fala_por_frases": "v1.7.0: começa a falar a primeira frase enquanto prepara as próximas (resposta longa sai bem mais rápido).",
        "fala_por_frases": True,
        "_provedor": "v1.7.0: edge = voz neural grátis da Microsoft (padrão; depende do servidor dela). local = voz gerada no PC (Piper, ~0,2 s por frase, sem internet; modelos na pasta vozes). elevenlabs = voz premium; só funciona com ELEVENLABS_API_KEY no .env E teto de caracteres maior que 0. Se faltar algo, volta sozinho para a edge.",
        "provedor": "edge",
        "_voz_local": "v1.7.0: voz do PC quando provedor = local: pt_BR-cadu-medium (grave e clara) ou pt_BR-faber-medium. Tom e velocidade valem para ela também.",
        "voz_local": "pt_BR-cadu-medium",
        "elevenlabs": {
            "_sobre": "v1.7.0: a chave NUNCA vai aqui; fica só no .env (ELEVENLABS_API_KEY). teto_caracteres_mes 0 = desligado. O plano grátis do ElevenLabs dá 10.000 caracteres por mês.",
            "voz_id": "",
            "modelo": "eleven_flash_v2_5",
            "teto_caracteres_mes": 0,
        },
    },
    "esfera": {
        "_sobre": "v1.7.0: a cara nova do Jarvis: esfera de partículas numa janela própria (http://127.0.0.1:8790, só este PC). Segure espaço para falar, T digita, N conversa nova, H detalhes, F tela cheia, Esc para.",
        "ativa": True,
        "abrir_ao_iniciar": True,
        "porta": 8790,
        "tela_cheia": False,
        "_esconder_janela_classica": "Com a esfera aberta, a janela antiga some (dá para trazer de volta pela engrenagem > Sistema).",
        "esconder_janela_classica": True,
        "_ao_fechar_a_esfera": "encerrar = fechar a esfera fecha o Jarvis. continuar = o Jarvis segue ouvindo em segundo plano.",
        "ao_fechar_a_esfera": "encerrar",
        "_legendas": "Mostra a resposta do Jarvis escrita embaixo da esfera enquanto ele fala.",
        "legendas": False,
        "_particulas": "Quantidade de pontos da esfera (1000 a 4000). Menos = mais leve.",
        "particulas": 3400,
    },
}


def _merge_defaults(user: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Completa ``user`` com os padrões sem sobrescrever nenhum valor do usuário."""
    merged: dict[str, Any] = copy.deepcopy(user)
    for key, default_value in defaults.items():
        if key not in merged:
            merged[key] = copy.deepcopy(default_value)
        elif isinstance(merged[key], dict) and isinstance(default_value, dict):
            merged[key] = _merge_defaults(merged[key], default_value)
    return merged


def default_settings_path() -> Path:
    """Caminho padrão do arquivo de configurações (raiz do projeto)."""
    return PROJECT_ROOT / SETTINGS_FILENAME


class JarvisSettings:
    """Acesso tipado ao ``configuracoes.json`` com padrões seguros para chaves ausentes."""

    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else default_settings_path()
        base = copy.deepcopy(DEFAULT_SETTINGS)
        self._data: dict[str, Any] = _merge_defaults(data, base) if data else base

    # -- ciclo de vida ------------------------------------------------------
    @classmethod
    def load(cls, path: Path | None = None) -> "JarvisSettings":
        """Lê o arquivo; se não existir, cria a partir dos padrões e salva."""
        target = Path(path) if path is not None else default_settings_path()
        data: dict[str, Any] | None = None
        if target.exists():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except Exception as exc:  # arquivo corrompido: usa padrões, sem apagar o original
                logger.warning("Não foi possível ler %s (%s); usando padrões.", target, exc)
        settings = cls(data=data, path=target)
        if data is None or _merge_defaults(data, DEFAULT_SETTINGS) != data:
            settings.save()
        return settings

    def save(self) -> bool:
        """Grava o arquivo de configurações (UTF-8, indentado)."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            return True
        except Exception as exc:
            logger.warning("Não foi possível salvar %s: %s", self._path, exc)
            return False

    @property
    def path(self) -> Path:
        return self._path

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    # -- acesso por caminho pontilhado --------------------------------------
    def get(self, dotted_path: str, default: Any = None) -> Any:
        """Retorna o valor em ``secao.subsecao.chave`` ou ``default`` se faltar."""
        node: Any = self._data
        for part in dotted_path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted_path: str, value: Any) -> None:
        """Define o valor em ``secao.subsecao.chave``, criando as seções se preciso."""
        parts = dotted_path.split(".")
        node = self._data
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value

    def get_str(self, dotted_path: str, default: str = "") -> str:
        value = self.get(dotted_path, default)
        return value if isinstance(value, str) else str(value)

    def get_bool(self, dotted_path: str, default: bool = False) -> bool:
        value = self.get(dotted_path, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "sim", "yes")
        return bool(value) if value is not None else default

    def get_int(self, dotted_path: str, default: int = 0) -> int:
        value = self.get(dotted_path, default)
        try:
            return int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    def get_float(self, dotted_path: str, default: float = 0.0) -> float:
        value = self.get(dotted_path, default)
        try:
            return float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    def get_list(self, dotted_path: str, default: list | None = None) -> list:
        value = self.get(dotted_path, default if default is not None else [])
        return list(value) if isinstance(value, (list, tuple)) else (default or [])


def load_app_settings(path: Path | None = None) -> JarvisSettings:
    """Atalho tolerante a falhas: qualquer erro retorna os padrões em memória."""
    try:
        return JarvisSettings.load(path)
    except Exception as exc:
        logger.warning("Configurações do aplicativo indisponíveis (%s); usando padrões.", exc)
        return JarvisSettings()
