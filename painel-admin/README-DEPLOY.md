# Jarvis — Painel Admin: guia de deploy (Supabase + Render)

Este guia coloca no ar o site onde você monitora o Jarvis, muda as
configurações e envia comandos — de qualquer lugar, com login.

**Como as peças se conectam**

```
Painel (site no Render)  <--login-->  Supabase (banco + autenticação)  <--chave anon-->  Jarvis (seu PC)
```

- O **Jarvis** publica status/eventos/memórias no Supabase e lê a config e os
  comandos pendentes (ciclo de ~15 segundos).
- O **painel** só mostra dados depois do login (Supabase Auth).
- Ninguém precisa abrir porta no seu PC nem deixar o computador exposto.

Você vai precisar de contas gratuitas no **supabase.com** e no **render.com**
(pode entrar com o Google/GitHub nos dois). Tempo estimado: 20–30 minutos.

---

## Parte 1 — Supabase (banco de dados + login)

### 1.1 Criar o projeto

1. Entre em **supabase.com** e faça login (pode ser com o Google).
2. Clique em **New project**.
3. Dê um nome (ex.: `jarvis`), crie uma senha de banco de dados e guarde-a
   (você quase não vai usar essa senha, mas não perca).
4. Escolha a região mais perto do Brasil (ex.: South America / São Paulo),
   se aparecer, e clique em **Create new project**. Aguarde ~2 minutos.

### 1.2 Criar as tabelas

1. No menu lateral do projeto, clique em **SQL Editor**.
2. Clique em **New query**.
3. Abra o arquivo `supabase/schema.sql` desta pasta, copie **tudo** e cole
   no editor.
4. Clique em **Run** (ou Ctrl+Enter). Deve aparecer “Success”.
   - Pode rodar de novo depois sem apagar nada: o script é idempotente.

Isso cria as tabelas `jarvis_status`, `jarvis_eventos`, `jarvis_config`,
`jarvis_comandos` e as de memória/conversa, já com as regras de segurança
(RLS): quem está logado no painel vê tudo; o Jarvis (sem login, só com a
chave anon) só escreve o que precisa e lê config/comandos.

### 1.3 Ativar o login por e-mail e senha

1. Menu lateral: **Authentication** → **Sign In / Providers** (em versões
   mais novas: **Authentication** → **Providers**).
2. Abra **Email** e deixe **habilitado**. Salve.
3. (Recomendado) Em **Authentication** → **Settings** (ou na própria tela do
   provedor), **desative** “Allow new users to sign up” / cadastro público,
   para só você ter conta. O painel tem o botão “Criar minha conta”, mas com
   o cadastro público fechado ele só funciona para quem já foi criado por
   você em 1.4 (ou para o seu e-mail, via convite). Se quiser deixar o
   cadastro aberto para você mesmo criar a conta pelo painel, deixe
   habilitado — mas saiba que qualquer pessoa com o link poderia tentar
   criar conta.

### 1.4 Criar o seu usuário administrador

1. **Authentication** → **Users** → **Add user** → **Create new user**.
2. Informe seu e-mail e uma senha forte. Marque **Auto Confirm User**
   (confirmar automaticamente), se a opção aparecer.
3. Clique em **Create user**. É com esse e-mail/senha que você entra no painel.

### 1.5 (Opcional) Login com Google

O botão “Entrar com Google” só funciona depois deste passo. Se não quiser,
pule — e-mail/senha já resolve. Se o provedor ainda não estiver ativado,
o painel avisa (“Login com Google ainda não está ativado no Supabase”) e
deixa o botão cinza, sem travar nada.

1. No Supabase: **Authentication** → **Providers** → **Google**. Anote a
   **Callback URL** mostrada ali; ela tem o formato:
   `https://SEU-PROJETO.supabase.co/auth/v1/callback`
2. Em outra aba, abra o **Google Cloud Console** (console.cloud.google.com),
   crie/selecione um projeto e vá em **APIs e serviços** → **Credenciais**.
3. **Criar credenciais** → **ID do cliente OAuth** → tipo **Aplicativo da Web**.
   - Se pedir, configure antes a “tela de consentimento OAuth” (externa,
     nome do app “Jarvis Painel”, seu e-mail).
   - Em **URIs de redirecionamento autorizados**, cole a Callback URL do
     passo 1.
   - Crie e copie o **Client ID** e o **Client Secret**.
4. De volta ao Supabase (Providers → Google), cole Client ID e Secret,
   **habilite** o provedor e salve.
5. Em **Authentication** → **URL Configuration**, adicione a URL do painel
   (a que o Render vai gerar na Parte 2, ex.:
   `https://jarvis-painel-admin.onrender.com`) em **Site URL** e em
   **Redirect URLs**. Sem isso o Google volta para o lugar errado.
   - Como o cadastro público está fechado (1.3), entrar com um Google
     diferente do seu usuário pode ser recusado; use o mesmo e-mail do
     usuário criado em 1.4 ou crie o usuário correspondente.

### 1.5b (Opcional) Login com GitHub

Igual ao Google, mas mais simples (sem Google Cloud):

1. No Supabase: **Authentication** → **Providers** → **GitHub**. Anote a
   **Callback URL** mostrada ali
   (`https://SEU-PROJETO.supabase.co/auth/v1/callback`).
2. Em outra aba, abra **github.com → Settings → Developer settings →
   OAuth Apps → New OAuth App**.
   - **Application name:** Jarvis Painel
   - **Homepage URL:** a URL do painel (ex.:
     `https://jarvis-painel-admin.onrender.com`)
   - **Authorization callback URL:** cole a Callback URL do passo 1.
3. Crie o app e copie o **Client ID**; clique em **Generate a new client
   secret** e copie o **Client Secret**.
4. De volta ao Supabase (Providers → GitHub), cole Client ID e Secret,
   **habilite** o provedor e salve.
5. Em **Authentication** → **URL Configuration**, confirme que a URL do
   painel está em **Site URL** e em **Redirect URLs**.

Se o provedor ainda não estiver ativado, o painel avisa e deixa o botão
“Entrar com GitHub” cinza — e-mail e Google continuam funcionando.

### 1.5c Login por telefone (não disponível de graça)

O painel mostra a nota “Login por telefone em breve — exige provedor de
SMS pago”. O Supabase só envia SMS com um provedor pago (Twilio, MessageBird
etc.); não existe SMS grátis. Por isso não há botão de login por telefone
— seria falso. Se um dia você contratar um provedor de SMS, ative **Phone**
em Authentication → Providers e avise o Dog para ligar o botão.

### 1.6 Copiar a URL e a chave anon

1. Menu lateral: **Settings** (engrenagem) → **API**.
2. Copie a **Project URL** (formato `https://SEU-PROJETO.supabase.co`).
3. Copie a chave **`anon` / `public`**.
4. ⚠️ **Nunca** copie a chave **`service_role`** para o site ou para o
   Jarvis. Ela ignora todas as regras de segurança. Ela não é usada em
   nenhum lugar deste projeto.

Guarde os dois valores: você vai colá-los em dois lugares (painel e Jarvis).

---

## Parte 2 — Render (hospedar o painel)

O painel é um site estático (HTML/CSS/JS, sem build). Há dois caminhos:

### Caminho A — Blueprint (recomendado)

1. Suba esta pasta `painel-admin` para um repositório no GitHub
   (pode ser um repositório só dela; o `render.yaml` já está pronto).
   - Antes de subir, você já pode colar a URL/chave anon no `config.js`
     (passo 2.3). A chave anon pode ficar no repositório: ela é pública
     por natureza e o acesso aos dados exige login.
2. Em **render.com**, faça login e clique em **New +** → **Blueprint**.
3. Conecte o GitHub, escolha o repositório e confirme. O Render lê o
   `render.yaml`, cria o serviço `jarvis-painel-admin` e publica.
4. Ao terminar, ele mostra a URL pública, algo como
   `https://jarvis-painel-admin.onrender.com`. Esse é o endereço do painel.

### Caminho B — Static Site manual

1. Suba a pasta para o GitHub (como acima).
2. Em **render.com**: **New +** → **Static Site** → escolha o repositório.
3. Configure:
   - **Name:** `jarvis-painel-admin`
   - **Build Command:** deixe vazio (ou `echo ok`)
   - **Publish Directory:** `.` (a raiz do repositório, se o `index.html`
     estiver nela; se a pasta `painel-admin` estiver dentro do repo, use
     `painel-admin`)
4. **Create Static Site** e aguarde o deploy.

> Se o repositório tiver o projeto Jarvis inteiro, aponte o Publish
> Directory para a pasta do painel — não publique o código do Jarvis.

### 2.3 Colar as chaves no painel

1. Abra `config.js` e troque os dois placeholders:
   - `COLE_AQUI_A_URL_DO_SUPABASE` → Project URL (passo 1.6)
   - `COLE_AQUI_A_CHAVE_ANON` → chave anon (passo 1.6)
2. Faça commit/push (ou edite direto no GitHub). O Render republica sozinho.
3. Abra a URL do painel: deve aparecer a tela de login (se aparecer
   “Falta conectar o Supabase”, os placeholders ainda estão lá).
4. Entre com o e-mail/senha do passo 1.4 (ou Google, se configurou).
   O painel abre com status “sem sinal” até o Jarvis conectar (Parte 3) —
   isso é normal.

---

## Parte 3 — Conectar o Jarvis (seu PC)

1. Na pasta do Jarvis, abra o arquivo `.env` (se não existir, crie um) e
   adicione as **mesmas** URL e chave anon:

   ```
   SUPABASE_URL=https://SEU-PROJETO.supabase.co
   SUPABASE_ANON_KEY=cole_a_chave_anon_aqui
   ```

   (Versões antigas usavam `SUPABASE_KEY`; a v1.3 aceita os dois nomes —
   prefira `SUPABASE_ANON_KEY` daqui em diante.)

2. Abra `configuracoes.json` e ligue o monitoramento (os nomes exatos das
   opções aparecem na tela de configurações do Jarvis, aba de
   monitoramento/nuvem, se você preferir mexer pela interface):
   - monitoramento/Supabase: **ligado**;
   - sincronizar texto das conversas: ligue só se quiser ver no painel o
     que foi falado/respondido. Desligado, sobem só status técnico e
     memórias — eventos de conversa vão sem o texto.
3. Reinicie o Jarvis. Em até ~15 segundos o painel deve mostrar **online**,
   versão, microfone e plano Gemini.
4. Teste o ciclo completo:
   - No painel, mude a sensibilidade e salve → o Jarvis aplica sozinho.
   - Clique em **Testar microfone** → o comando aparece como `pendente`,
     depois `concluido` com o resultado.

---

## Segurança — o que você precisa saber

- **Chave anon é “pública-ish”.** Ela fica visível no site (qualquer pessoa
  pode ver o `config.js`) e no seu PC. Por desenho, com ela só é possível:
  publicar status/eventos/memórias/conversas, ler a config e os comandos, e
  marcar comandos como concluídos. **Ler** eventos, conversas e memórias
  exige login. Ou seja: alguém com a chave poderia fingir um status ou ler
  seus comandos/config, mas não ler suas conversas.
  - Para uso pessoal, esse é o equilíbrio que permite o Jarvis funcionar
    sem login no PC. Se um dia desconfiar que a chave vazou de verdade,
    gere outra em **Settings → API** (reset da chave anon/JWT secret) e
    troque no `config.js` e no `.env`.
- **Nunca** use a chave `service_role` no site, no `.env` do Jarvis ou em
  repositório. Ela passa por cima de todas as regras.
- **Cadastro público fechado** (passo 1.3) + senha forte no seu usuário.
  Quem tiver seu login tem acesso total ao painel e aos dados.
- O painel atualiza por **polling a cada 10 segundos** (sem realtime):
  simples, gratuito e suficiente. “Online” significa status publicado nos
  últimos 45 segundos; se o PC desligar, o badge vira “offline” sozinho.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| “Falta conectar o Supabase” | `config.js` ainda com `COLE_AQUI_...` ou deploy antigo em cache |
| Login recusa e-mail/senha | Usuário não criado (1.4), e-mail não confirmado ou provedor Email desligado (1.3) |
| Google volta para página errada | Faltou cadastrar a URL do Render em Authentication → URL Configuration (1.5) |
| Painel loga, mas tudo vazio / “sem sinal” | Jarvis desligado, `.env` sem URL/chave, monitoramento desligado ou schema não rodado (1.2) |
| Comando fica `pendente` para sempre | Jarvis offline ou versão antiga sem o ciclo de comandos |
| Erro de permissão (RLS) ao salvar | Schema rodado pela metade: rode o `schema.sql` inteiro de novo |
