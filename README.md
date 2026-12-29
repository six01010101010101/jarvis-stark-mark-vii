# J.A.R.V.I.S. — Assistente de Voz Local & Agente de IA (Edição Standalone)

> **Criado por Ken Kobayashi** · GitHub: [https://github.com/six01010101010101](https://github.com/six01010101010101)

Assistente de voz em **Português do Brasil** com arquitetura modular, voz neural humanizada, controle seguro da máquina Windows (Allowlist + confirmação proporcional), biblioteca de conhecimento SQLite FTS5, planejamento de viagens, orquestrador de agentes de código e **conector plug-and-play opcional para o seu próprio Escritório Virtual**.

## Recursos incluídos
- **PT-BR travado** (só troca de idioma quando você mandar) + higienização fonética de siglas e termos técnicos.
- **Respostas em 2 velocidades**: `< 1 s` para perguntas rápidas/óbvias (Ollama local) e `"Só um instante."` + `<= 5 s` para perguntas complexas.
- **Conversa contínua de amigo fiel**: fecha após 10 s de silêncio ou `"Jarvis Stop"`, e volta com `"Jarvis Open"`.
- **Sinalização falada** ao abrir/fechar apps, janelas e sites + **confirmação obrigatória** em alterações de hardware/Windows/arquivos perigosos.
- **Biblioteca local (`jarvis_memory.db`)**: lê livros em `.pdf`, `.epub`, `.txt` e `.md` e indexa em SQLite FTS5 + aprendizados estruturados.
- **Multi-cérebro pronto para sua conta**: Ollama local (`llama3.2:3b`), Google Gemini e Claude Code.
- **Conector opcional de Escritório Virtual**: integre sua própria Agência, n8n, Hub de IA, Pixel Agents, AdsPower/Dolphin Anty e Supabase sem depender da máquina do autor.

## Instalação Rápida (Windows — Conta ADM)
1. Baixe ou clone este repositório.
2. Clique com o botão direito em **`INSTALAR_JARVIS_ADM.bat`** → **Executar como Administrador** (ou rode `powershell -ExecutionPolicy Bypass -File .\INSTALAR_JARVIS_ADM.ps1`).
3. O instalador configura automaticamente:
   - Python `.venv` e todas as dependências;
   - **Ollama local** + download do modelo rápido `llama3.2:3b`;
   - **Gemini API** (pede sua chave pessoal e grava apenas no seu `.env` local);
   - **Claude Code CLI** (faça login na sua conta com `claude login`).
4. Inicie com **`INICIAR_JARVIS.bat`**.

## Integrar ao seu próprio Escritório Virtual (Opcional)
1. Renomeie `config.escritorio.example.json` para `config.escritorio.json`.
2. Troque `"ativo": false` para `"ativo": true` e informe as URLs locais dos seus serviços (Agência, n8n, Hub de IA, Pixel Agents, AdsPower/Dolphin Anty).

## Créditos & Licença
- Autor e Idealizador: **Ken Kobayashi** — [https://github.com/six01010101010101](https://github.com/six01010101010101)
- Consulte `CREDITOS.md` para detalhes completos.
