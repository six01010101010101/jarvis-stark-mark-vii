# Jarvis 1.7.0 — assistente de voz do Escritório Virtual

Assistente de voz para Windows (tkinter + SpeechRecognition + Edge-TTS + Gemini), baseado no
projeto original `Jarvis_1.0` de Carlos-CGS, atualizado e modularizado. Faz parte do Escritório
Virtual do Ken (Agência de agentes, Painel Admin, n8n, Hub de IA e Pixel Agents).

> **Vai usar o Jarvis no seu PC?** Siga o [COMO-CONFIGURAR.md](COMO-CONFIGURAR.md): você entra com as suas
> próprias contas e coloca as suas chaves. Este repositório não traz nenhuma senha, chave secreta ou dado pessoal.

![appRodandoJarvis](assets/jarvisImg.png)

## O que há de novo na 1.7.0 — a Esfera

A janela do Jarvis agora é uma esfera de partículas, numa janela própria (abre sozinha pelo atalho da Área de Trabalho).

| O quê | Como |
| --- | --- |
| Falar | A conversa começa dizendo “Jarvis”; para continuar sem o nome, segure **espaço** (ou o botão vermelho do microfone) e solte para enviar. |
| Digitar / conversa nova / conversa escrita | **T** / **N** / **H** |
| Engrenagem (todas as informações e configurações) | Botão no canto ou **G**: visão geral, voz, microfone, conversa, inteligência, esfera e sistema. Painéis arredondados, cinza com destaque vermelho (#E0162B) |
| Tela cheia / parar a fala | **F** / **Esc** |
| Voz | Variedade Jarvis: grave (padrão), sereno, mordomo, internacional, direto, natural. Botão “Ouvir” antes de usar. |
| Voz no PC | Engrenagem > Voz > “Onde a voz é gerada”: **No PC** usa o Piper (vozes abertas Cadu e Faber, em `vozes/`), ~0,2 s por frase e sem internet; **Microsoft** usa o Antônio pela internet (o servidor dela varia de 0,4 s a 7 s por frase). Tom e velocidade valem para as duas. Os modelos não vão para o git; para baixar de novo: `.venv\\Scripts\\python -m piper_tts.download_voices --download-dir vozes pt_BR-cadu-medium pt_BR-faber-medium` |
| Rapidez | Meta de até 3 s entre você parar de falar e a voz começar. O Claude manda a 1ª frase enquanto pensa no resto; a voz usa conexões já abertas (3 pedidos por frase, vale o primeiro). Se ainda assim passar do prazo, sai uma fala curta do cache (“Vejamos.”) e a resposta vem logo depois. Dólar, euro, bitcoin, Ibovespa, S&P 500, Nasdaq e leads respondem na hora, com cartões |
| Jeito de falar | Fala como gente: curto por padrão, mais longo quando você pede detalhe ou leitura, várias perguntas respondidas na ordem e emendadas. O tratamento (Engrenagem > Conversa > “Como ele te chama”, hoje **Chefe**) sai no máximo uma vez a cada 3 minutos, nunca em toda resposta. |
| Visual | Tudo arredondado, em vidro escuro com luz e sombra: a luz vem de cima (borda acesa), a sombra é macia; botões saltam ao passar o mouse e afundam ao clicar; conversa escrita em balões; barras de ajuste preenchidas em vermelho. |
| Transcrição | O Google tem duas portas: se a 1ª demora mais que ~1 s (um pouco mais em frase longa), a 2ª começa junto e vale a que responder primeiro. Antes, a 2ª só começava depois de a 1ª desistir. |
| Claude no limite do plano | O cérebro usa o plano Pro do Claude Code (o mesmo limite de 5 h das sessões de trabalho). Quando o limite acaba, o Jarvis diz até que horas, responde pela reserva (Gemini com no máximo 8 s por modelo, depois o Ollama do PC) e, se nada responder em 14 s, avisa que as IAs estão congestionadas — nada de minutos em silêncio |
| Transcrição do “segure espaço” | Whisper na placa de vídeo (pela Agência); se ela estiver fechada, Google com redução de ruído |
| Tempos | Cada pedido grava quanto levou até o Jarvis começar a falar (`logs/esfera-tempos.jsonl` e a linha “Tempo de resposta” no diagnóstico) |

Segurança da esfera: só neste PC (127.0.0.1:8790), chave sorteada a cada abertura, checagem de Host e Origin
(um site aberto no navegador não manda no Jarvis), limites de tamanho e a engrenagem só mexe numa lista fechada de
opções (a confirmação de ações perigosas não pode ser desligada por ela). ElevenLabs é opcional e fica desligado:
só liga com `ELEVENLABS_API_KEY` no `.env` **e** um teto mensal de caracteres maior que zero.

## O que há de novo na 1.6.0

| Área | O que mudou |
|---|---|
| Visual | Identidade sóbria (grafite, papel e verde), igual ao Painel do escritório. Sem holograma, sem textos em caixa alta, fonte Segoe UI. |
| Microfone | Redução de ruído antes da transcrição: filtro de graves (ventilador, ar-condicionado) e limpeza de chiado. Força e corte ajustáveis. |
| Voz | Leitura natural: sem emojis e markdown, "R$ 10,50" vira "10 reais e 50 centavos", "15%" vira "15 por cento", horas e abreviações por extenso. |
| Ajustes de voz | Velocidade, volume e tom valem para a voz neural; dá para escolher a voz (Antônio, Francisca, Thalita, Duarte, Raquel). |
| Configurações | Editou o `configuracoes.json` (ou pelo Painel Admin)? O Jarvis aplica sozinho em até 3 s, sem reiniciar. |
| Painel Admin local | Status ao vivo, comandos com senha (só neste PC/Wi-Fi), XP e conquistas da gamificação. |
| Segurança | O Jarvis não envia mais a pasta ao GitHub sozinho; logs, configurações e bancos ficam fora do repositório. Comandos livres vindos da nuvem são recusados. |

### Configurações novas (`configuracoes.json`)

| Chave | Padrão | Para que serve |
|---|---|---|
| `audio_e_microfone.reducao_de_ruido` | `true` | Liga a limpeza do áudio antes de transcrever |
| `audio_e_microfone.forca_da_reducao_de_ruido` | `0.5` | 0 = leve, 1 = forte |
| `audio_e_microfone.filtro_de_graves_hz` | `90` | Corta sons abaixo disso (0 = desliga) |
| `voz_do_jarvis.tom_hz` | `0` | -30 (mais grave) a +30 (mais agudo) |
| `voz_do_jarvis.voz_neural` | `""` | Vazio = pelo perfil; ou o nome da voz |
| `voz_do_jarvis.leitura_natural` | `true` | Lê números, valores e símbolos como gente |
| `painel_local.ativo` | `true` | Liga a conexão com o Painel Admin (127.0.0.1:5691) |
| `atualizacoes.enviar_projeto_ao_github_ao_abrir` | `false` | Envio automático ao GitHub (desligado por segurança) |

### Testes

```powershell
.venv\Scripts\python.exe -m pytest tests -q
```

665 testes passando na 1.6.0.

## Instalação (PowerShell)

```powershell
cd "$env:USERPROFILE\Downloads\Jarvis"
powershell -ExecutionPolicy Bypass -File install.ps1
```

O script instala o Python 3.12 (se preciso), cria o `.venv`, instala as dependências, roda os testes,
cria o `.env` e um atalho **Jarvis** na Área de Trabalho.

Depois, edite o arquivo `.env` e preencha:

- `GEMINI_API_KEY`: chave gratuita em <https://aistudio.google.com/apikey>
- `JARVIS_USER_NAME`: seu nome (usado na saudação)

## Execução

- Clique duas vezes no atalho **Jarvis** da Área de Trabalho, ou em `iniciar_jarvis.bat`, ou
- `.venv\Scripts\python -m jarvis` (mostra os logs no terminal).

Clique em **Iniciar Assistente**, diga **"Jarvis"** e, depois da resposta, diga o comando.
Também dá para falar tudo de uma vez: *"Jarvis, que horas são"*.

## Comandos suportados

| Fale | Ação |
|---|---|
| Pesquisar *assunto* | Responde com o Gemini, no estilo do Jarvis |
| Tocar música | Pergunta a música e abre a busca no YouTube |
| Minha música preferida é *música* do *artista* | Guarda a música e o artista preferidos na memória |
| Meu estilo preferido é *estilo* | Guarda o estilo musical preferido na memória |
| Qual é minha música preferida | Responde a música preferida guardada na memória |
| Tocar minha música preferida no Spotify | Abre o app do Spotify e toca a música preferida guardada |
| Tocar *música* no Spotify | Busca e toca a música no app do Spotify |
| Abrir navegador | Abre o navegador padrão |
| Abrir calculadora / Paint / bloco de notas | Abre o app do Windows |
| Abrir Excel / Word | Abre o Microsoft Office (se instalado) |
| Abrir CMD | Abre o prompt de comando |
| Consertar internet | Abre Configurações › Solução de problemas (o MSDT foi aposentado no Windows 11 24H2+) |
| Abrir VS Code | Abre o Visual Studio Code |
| Que horas são / Que dia é hoje | Informa a hora/data |
| Transcrever | Dita uma mensagem e salva em `mensagens_salvas.txt` na Área de Trabalho |
| Jarvis, me dá um conselho | Conselho de amigo, com conversa aberta para continuar |
| Jarvis, conta uma piada | Piada (sem repetir a mesma) e a conversa continua |
| Estou triste / cansado | Acolhimento de amigo e conversa |
| Desligar sistema | Desliga o assistente |

Os comandos não diferenciam maiúsculas/minúsculas nem acentos.

## Configurações (estilo jogo/app)

O arquivo **`configuracoes.json`**, na raiz do projeto, guarda as configurações do
aplicativo — como a tela de configurações de um jogo. Ele pode ser editado direto
ou pelo botão **⚙ Configurações** dentro do Jarvis, nas abas Geral, Áudio e
Microfone, Voz, Inteligência Artificial, Atualizações, Interface, Privacidade e
Desenvolvedor. Valores que você mudar **nunca são apagados nas atualizações**.

## Microfone: seleção e teste

- Ao abrir, o Jarvis já entra no microfone certo: primeiro o que você escolheu
  da última vez (**guardado pelo nome** em `configuracoes.json`, campo
  `microfone_nome` — o índice muda ao reiniciar, o nome não); se não houver
  escolha salva, o **microfone padrão de entrada do Windows**. A heurística de
  palavras-chave antiga só entra como último recurso e nunca vence o padrão do
  Windows (era ela que fazia o seletor abrir em outro microfone). Se o
  microfone salvo não estiver ligado, ele usa o padrão do Windows **e avisa**
  na linha de saúde do painel.
- A lista mostra cada microfone físico **uma vez só** (duplicatas
  MME/DirectSound/WASAPI são juntadas, preferindo WASAPI), com nomes limpos.
- O **medidor de nível/sensibilidade é ao vivo** desde que a janela abre,
  antes mesmo de "Iniciar Assistente": trocou o microfone no seletor, o
  medidor passa a mostrar o novo aparelho na hora (a linha de saúde nomeia o
  aparelho ativo). Durante a captura, o medidor vem do próprio listener —
  nunca dois fluxos no mesmo aparelho. O slider de sensibilidade move o
  limiar do medidor e o da captura.
- Escolha o microfone no painel de áudio (ou nas Configurações). A seleção só é
  dada como aplicada quando o dispositivo **realmente abre** — se ele falhar, o
  Jarvis avisa e mostra que está usando o padrão do Windows.
- O microfone escolhido **nunca é trocado sozinho** se ficar sem sinal: o painel
  mostra o aviso "sem sinal" com a orientação (botão de mudo do fone, permissão
  do Windows em Configurações › Privacidade e segurança › Microfone, dispositivo
  certo selecionado).
- Botão **🎧 Testar** (painel e Configurações) verifica o microfone na hora; o
  teste também roda ao abrir, se a opção estiver ligada nas configurações.
- Microfones "baixinhos" contam com **ganho automático (AGC)** antes da
  detecção de voz.

## Conversa como amigo (v1.2.1)

Chame **"Jarvis"** e converse: a saudação é pelo nome e a conversa **fica
aberta** para você continuar sem repetir a palavra de ativação (dentro do
ciclo de paciência). Tudo que você fala — conversa e comando — é guardado na
memória (episódica + fatos + preferências), e as respostas usam esse contexto:
ele lembra da sua música preferida, do que você contou e da conversa recente.
Peça conselho (*"Jarvis, me dá um conselho"*), opinião (*"o que você acha?"*),
piada (*"conta uma piada"*, *"outra piada"*) ou só desabafe (*"estou
cansado"*). Mesmo sem internet/cota do Gemini, o modo offline responde como
amigo, com variedade e sem repetir a mesma frase. Comandos de verdade
(abrir app, Spotify, timers) continuam executando como comando.

## Atualizações automáticas (estilo launcher de jogo)

O Jarvis verifica o manifesto **`update.json`** publicado no repositório do
projeto (ou no endereço definido nas configurações):

- **Modo automático**: verifica ao abrir e no intervalo configurado, baixa em
  segundo plano, confere o **sha256**, prepara a atualização e aplica ao
  fechar/reabrir pelo script `aplicar_atualizacao.ps1`, que **preserva**
  `.env`, `jarvis_memory.db`, `configuracoes.json` e `.venv` e guarda a versão
  anterior em `backup-pre-update`.
- **Modo avisar**: só avisa que há versão nova; a atualização começa quando
  você aperta **Atualizar agora** (Configurações › Atualizações).
- **Modo desligado**: nunca procura.

Para publicar uma versão nova: gere o zip do projeto, calcule o sha256 dele,
suba o zip numa Release do GitHub e atualize `version`, `url` e `sha256` no
`update.json` da raiz do repositório (o próprio arquivo traz o passo a passo).

## Inteligência artificial: plano do Gemini e IAs gratuitas

- **Detecção de plano**: com `inteligencia_artificial.gemini.plano = "auto"`, o
  Jarvis sonda a API com a sua chave e detecta se ela é do plano **gratuito**
  ou **Pro** (a API não informa o plano — a detecção é por acesso aos modelos).
  O resultado fica em cache por 24h e aparece no topo da janela. No Pro, ele
  usa o modelo Pro configurado e liga a mente coletiva; no gratuito, usa o
  modelo econômico. Dá para forçar o plano nas configurações.
- **IAs gratuitas de reserva**: se o Gemini falhar ou acabar a cota, o Jarvis
  tenta, na ordem das configurações, os provedores gratuitos que tiverem chave
  no `.env`: **Groq, OpenRouter, DeepSeek, Hugging Face e Mistral** (veja o
  `.env.example` para saber onde pegar cada chave gratuita). Sem chave, o
  provedor fica desligado.

## Microfone definitivo + Painel Admin (v1.3.0)

- **Taxa nativa do aparelho**: a captura abre o microfone na taxa/canais
  nativos dele (ex.: 48 kHz estéreo via WASAPI) e converte para 16 kHz mono
  para o reconhecimento. Antes, a captura pedia 16 kHz mono fixo — formato
  que o WASAPI costuma recusar ou entregar em silêncio, mesmo com o medidor
  funcionando (ele já abria na taxa nativa).
- **Fallback entre host APIs**: se a entrada escolhida (WASAPI) não abrir ou
  ficar sem sinal, o Jarvis tenta o **mesmo microfone físico** via
  DirectSound/MME, avisando na tela e no log — nunca troca calado para outro
  aparelho.
- **Botão "🔎 Detectar meu microfone"**: fale por ~3 segundos; ele sonda cada
  aparelho, escolhe o que capta sua voz de verdade e guarda pelo nome.
  Na primeira abertura (sem microfone salvo) ele oferece a detecção.
- **Diagnóstico visível**: linha de status com aparelho/host API/taxa, log em
  `logs/diagnostico-jarvis.txt`, botões **📋 Copiar diagnóstico** e **🗂️ Logs**.
- **Painel Admin (opcional, Render + Supabase)**: site em `painel-admin/`
  (pasta ao lado do projeto) com login Supabase (e-mail/senha ou Google) para
  monitorar status/microfone/eventos/memória e ajustar sensibilidade,
  microfone, modo amigo, palavra de ativação e enviar comandos. Para ligar:
  `SUPABASE_URL` + `SUPABASE_ANON_KEY` no `.env` e
  `monitoramento.supabase_ativado: true` no `configuracoes.json`
  (passo a passo em `painel-admin/README-DEPLOY.md`). Sem as chaves, o Jarvis
  funciona 100% local como antes. Comandos destrutivos nunca rodam pelo
  painel — só com confirmação local no PC.

## Arquitetura

```
jarvis/
├── app.py              composição (cria dependências, liga UI e assistente)
├── assistant.py        loop: saudação, palavra de ativação, despacho
├── config.py           leitura/validação do .env
├── settings.py         configurações do aplicativo (configuracoes.json)
├── contracts.py        protocolos (Speaker, Listener, AnswerProvider...) e exceções
├── text_utils.py       normalização de texto
├── commands/           registro + comandos (sistema, info, mídia)
├── services/           Gemini, atualizador, IAs de reserva, abertura de programas
├── speech/             microfone (Google Speech) e voz (SAPI5)
└── ui/                 janela tkinter, tema e tela de configurações
```

## Testes

```powershell
.venv\Scripts\python -m pytest
```

## Requisitos

- Windows 10/11, microfone e alto-falante
- Internet (reconhecimento de fala do Google e API do Gemini)
- Para voz em português: Configurações › Hora e idioma › Fala › adicionar voz *Português (Brasil)*

> Por que não Docker? O assistente abre programas do Windows (calc, Paint, Office, CMD, Configurações)
> e usa o microfone, o áudio e a interface gráfica do sistema. Um container Linux do Docker Desktop
> não tem acesso a nada disso, por isso a instalação é nativa.
