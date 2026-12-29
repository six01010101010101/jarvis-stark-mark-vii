# Instalar o Jarvis e entrar com as SUAS contas

Este repositório é público e não traz nenhuma senha, chave secreta ou dado pessoal (a única chave que vem é a
pública do painel do autor, em `painel-admin/config.js`, que você troca pela sua no passo 6). Para o Jarvis
funcionar no seu computador, você entra com as suas próprias contas e coloca as suas próprias chaves. Tudo isso fica só no seu PC:
no arquivo `.env` e no `configuracoes.json`, que nunca vão para o GitHub (estão no `.gitignore`).

## 1. O que você precisa

- Windows 10 ou 11, microfone e caixa de som (ou fone).
- Python 3.12. Se não tiver, o instalador do Jarvis baixa sozinho (pelo winget). Se preferir instalar à mão, use o
  [python.org](https://www.python.org/downloads/) e marque **Add python.exe to PATH**.
- Microsoft Edge (já vem no Windows): a janela da Esfera abre nele.
- Uma conta Google (para a chave grátis do Gemini) e, se quiser o cérebro principal, uma assinatura do Claude
  (plano Pro ou superior).

## 2. Baixar e instalar

1. No GitHub, clique em **Code > Download ZIP** e extraia numa pasta sua (ou use
   `git clone https://github.com/six01010101010101/jarvis-stark-mark-vii.git`).
2. Dê dois cliques em `CLIQUE-PARA-ABRIR-O-JARVIS.bat`. Na primeira vez ele instala o Python 3.12 (se faltar),
   cria o ambiente (`.venv`), instala as dependências, cria o seu `.env` a partir do `.env.example`, pergunta o
   seu nome e a sua chave do Gemini e cria o atalho **Jarvis** na Área de Trabalho. Depois, abra pelo atalho.

Se preferir fazer à mão, no PowerShell, dentro da pasta:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

## 3. Suas chaves (arquivo `.env`)

Abra o `.env` no Bloco de Notas e preencha. Nunca envie esse arquivo para ninguém nem para o GitHub.

| Variável | Precisa? | Como conseguir, com a sua conta |
| --- | --- | --- |
| `GEMINI_API_KEY` | Sim | Entre em [aistudio.google.com/apikey](https://aistudio.google.com/apikey) com a sua conta Google e clique em **Create API key** (grátis). |
| `JARVIS_USER_NAME` | Sim | O seu nome, usado na saudação. |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `HUGGINGFACE_API_KEY`, `MISTRAL_API_KEY` | Não | IAs de reserva, usadas quando o Gemini falha. Os links para criar cada chave estão no próprio `.env.example`. |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Não | Só se você quiser o Painel Admin na nuvem (passo 6). |
| `GOOGLE_SPEECH_KEY` | Não | Uma chave sua da Speech API do Google. Sem ela, o Jarvis usa a chave pública que a própria biblioteca SpeechRecognition já usa. |
| `ELEVENLABS_API_KEY` | Não | Voz paga do ElevenLabs. Só é usada com um teto de caracteres por mês no `configuracoes.json` (`voz_do_jarvis.elevenlabs.teto_caracteres_mes`; 0 = desligado). |
| `ANTHROPIC_API_KEY` | Não | Só para deixar o Claude cobrado por uso entrar no "conselho de IAs" (desligado por padrão). **Não** é usada pelo cérebro principal (passo 4). |
| `JARVIS_WAKE_WORD`, `JARVIS_LANGUAGE`, `JARVIS_MIC_INDEX` | Não | Palavra que chama o Jarvis (padrão "jarvis"), idioma e número do microfone. |

As outras variáveis do código (`N8N_WEBHOOK_URL`, `OLLAMA_URL`, `HUB_LOCAL_URL`, `MEMORIA_COMPARTILHADA_*`,
`ESCRITORIO_VIRTUAL`, `PIXEL_AGENTS_LAUNCHER`, `MUSE_*`) servem para integrações locais opcionais (passo 8). Deixe
vazias se não usar.

## 4. O cérebro: Claude Code com a SUA assinatura

O cérebro principal é o Claude Code, usando o login da sua assinatura do Claude (sem cobrança por uso e sem chave no
`.env`).

1. Instale o Claude Code. No PowerShell:

   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```

2. Abra um terminal, digite `claude` e entre com a sua conta do Claude (plano Pro ou superior).
3. Pronto: o Jarvis acha o `claude` sozinho e usa esse login.

Sem o Claude Code, o Jarvis continua funcionando com o Gemini.

## 5. Seus dados pessoais (opcional)

- Voz, microfone e conversa se ajustam pela **engrenagem** (tecla **G**). O resto fica no `configuracoes.json`, que o
  Jarvis cria na primeira abertura. O jeito como ele te chama é o campo `conversa.tratamento` (ex.: Chefe, Senhor
  ou o seu nome).
- Os atalhos "meu WhatsApp", "meu Instagram" e "meu YouTube" usam o perfil em `jarvis/services/user_profile.py`.
  Troque os exemplos (`Seu Nome`, `seu-email-...@exemplo.com`, `5511900000000`, `seu_instagram`) pelos seus. O
  WhatsApp vai só com números: DDI + DDD + número.

## 6. Painel Admin na nuvem (opcional)

O painel mostra o status do seu Jarvis de qualquer lugar. Siga o guia completo em
[painel-admin/README-DEPLOY.md](painel-admin/README-DEPLOY.md). Em resumo:

1. Crie um projeto grátis em [supabase.com](https://supabase.com) com a sua conta.
2. Abra `painel-admin/supabase/schema.sql`, troque os e-mails de exemplo pelos seus (só eles poderão ser
   administradores) e rode o arquivo no **SQL Editor** do Supabase.
3. Em **Project Settings > API**, copie a **Project URL** e a chave **anon public**:
   - cole no `.env` (`SUPABASE_URL` e `SUPABASE_ANON_KEY`);
   - cole também em `painel-admin/config.js`. O que vem neste repositório aponta para o painel do autor:
     troque pelos seus valores.
4. Publique o painel no [render.com](https://render.com) com a sua conta, seguindo a Parte 2 do guia (Blueprint ou
   Static Site).

Nunca coloque a chave `service_role` do Supabase em nenhum arquivo do projeto: ela dá acesso total ao banco.

## 7. Voz gerada no PC (opcional)

Para usar a voz que roda sem internet (Piper), baixe as vozes uma vez:

```powershell
.venv\Scripts\python -m piper_tts.download_voices --download-dir vozes pt_BR-cadu-medium pt_BR-faber-medium
```

Depois escolha em Engrenagem > Voz > "Onde a voz é gerada" > **No PC**.

## 8. Integrações locais (opcional)

O Jarvis funciona sozinho. Se você tiver serviços locais (n8n, Ollama, um hub de IA ou o Escritório Virtual), aponte
as variáveis do passo 3 para os endereços deles. Para automações de WhatsApp, use sempre um número comercial
separado, nunca o seu pessoal.

## 9. Segurança

- Ficam fora do GitHub: `.env`, `configuracoes.json`, `jarvis_memory.db` (a memória do Jarvis), `logs/` e as vozes
  baixadas.
- Se você publicar a sua própria cópia, gere o commit com `python tools/publicar_github.py`. Ele troca os dados
  pessoais por exemplos, só deixa passar o código e este passo a passo, e confere que nenhuma chave vai junto.
- O envio automático para o GitHub ao abrir vem desligado (`atualizacoes.enviar_projeto_ao_github_ao_abrir`).
  Deixe assim.
