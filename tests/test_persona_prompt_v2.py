"""Testes da identidade operacional, transparência, autocrítica e saneamento do prompt do Jarvis."""

from __future__ import annotations

from jarvis.services import conversational_engine, persona
from jarvis.services.pc_agent import PCAgent


def test_prompt_base_contem_todos_pilares_da_identidade_local() -> None:
    prompt = persona.prompt_base()
    # Identidade operacional local
    assert "sistema operacional e assistente de IA" in prompt
    assert "autônoma, ágil" in prompt
    # Identidade e Tom
    assert "Direto e Humano" in prompt
    assert "Transparência e Humildade" in prompt
    assert "você é uma IA" in prompt
    assert "corrija-se imediatamente" in prompt
    assert "Autocrítica" in prompt
    assert "verifique a viabilidade" in prompt
    # Regras de Operação, Memória e Aprendizagem Contínua
    assert "Confirmação" in prompt and "Confirma?" in prompt
    assert "Contexto Local" in prompt
    assert "Memória e Discernimento" in prompt
    assert "Aprendizagem Contínua" in prompt
    # Fluxo de Execução e Segurança/Saneamento
    assert "FLUXO DE EXECUÇÃO" in prompt
    assert "Segurança e Saneamento" in prompt
    assert "verifique logs" in prompt
    # Compatibilidade com regras de voz sem markdown e concisão
    assert "SÓ o que foi perguntado" in prompt
    assert "pessoa de verdade" in prompt


def test_conversational_prompt_alinhado_com_identidade_e_transparencia() -> None:
    p = conversational_engine.CONVERSATIONAL_SYSTEM_PROMPT
    assert "sistema operacional e assistente de IA" in p
    assert "DIRETO E HUMANO" in p
    assert "TRANSPARÊNCIA, HUMILDADE E AUTOCRÍTICA" in p
    assert "MEMÓRIA, DISCERNIMENTO E APRENDIZAGEM CONTÍNUA" in p
    assert "SEGURANÇA E CONFIRMAÇÃO" in p


def test_local_system_prompt_nao_trunca_regras_principais() -> None:
    agent = PCAgent(client=None, toolbox=None, router=None, system_prompt=persona.prompt_base)  # type: ignore[arg-type]
    local_prompt = agent._local_system_prompt()
    assert "FLUXO DE EXECUÇÃO" in local_prompt
    assert "Segurança e Saneamento" in local_prompt
    assert "verifique logs" in local_prompt
