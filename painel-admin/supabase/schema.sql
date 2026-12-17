-- ============================================================================
-- Jarvis — Painel Admin: schema do Supabase
-- Cole este arquivo inteiro no SQL Editor do Supabase e clique em "Run".
-- Pode rodar de novo sem apagar dados (tudo é "if not exists" / idempotente).
--
-- Como a segurança funciona aqui (leia, é importante):
--   * O painel (site no Render) usa a chave "anon" + login do Supabase Auth.
--     Depois do login, o usuário vira "authenticated" e tem acesso total.
--   * O Jarvis no PC usa só a chave "anon" (sem login). Por isso o papel
--     "anon" recebe apenas o mínimo para o aparelho funcionar: publicar
--     status/eventos, ler a config, ler comandos pendentes e marcar o
--     resultado, e enviar memórias/conversas.
--   * TRADEOFF: a chave anon é "pública-ish" (fica no site e no PC). Quem
--     tiver essa chave poderia ler jarvis_config/jarvis_comandos e fingir
--     um status/evento. Os dados sensíveis (eventos, conversas, memórias)
--     NÃO podem ser lidos sem login. Para uso pessoal isso é aceitável;
--     se a chave vazar, gere outra em Settings > API e troque no site/.env.
--   * NUNCA coloque a chave "service_role" no site nem no Jarvis: ela
--     ignora todas as regras abaixo.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- Tabelas do painel / monitoramento
-- ----------------------------------------------------------------------------

-- Estado atual do Jarvis (uma única linha, id = 1, atualizada por upsert).
create table if not exists public.jarvis_status (
    id               int primary key check (id = 1),
    online           boolean,
    versao           text,
    microfone_nome   text,
    microfone_sinal  text,
    plano_gemini     text,
    ultimo_comando   text,
    ultima_resposta  text,
    ultimo_erro      text,
    iniciado_em      timestamptz,
    atualizado_em    timestamptz
);

-- Linha do tempo de eventos (ligou, comando, resposta, erro, ...).
create table if not exists public.jarvis_eventos (
    id         bigint generated always as identity primary key,
    tipo       text,
    texto      text,
    criado_em  timestamptz default now()
);

-- Configurações editáveis pelo painel (uma única linha, id = 1).
create table if not exists public.jarvis_config (
    id                 int primary key check (id = 1),
    sensibilidade      numeric,
    microfone_nome     text,
    modo_amigo         boolean,
    palavra_ativacao   text,
    atualizado_em      timestamptz
);

-- v1.3.2 (Painel Admin v2): novas colunas das abas de configurações.
-- Idempotente: roda de novo sem erro em bancos que já têm a v1.3.0/v1.3.1.
-- Os nomes espelham as chaves de configuracoes.json do Jarvis no PC.
alter table public.jarvis_config add column if not exists nome_usuario text;
alter table public.jarvis_config add column if not exists idioma text;
alter table public.jarvis_config add column if not exists ganho_automatico boolean;
alter table public.jarvis_config add column if not exists avisar_sem_sinal boolean;
alter table public.jarvis_config add column if not exists voz_perfil text;
alter table public.jarvis_config add column if not exists voz_velocidade int;
alter table public.jarvis_config add column if not exists voz_volume numeric;
alter table public.jarvis_config add column if not exists responder_em_voz_alta boolean;
alter table public.jarvis_config add column if not exists plano_gemini text;
alter table public.jarvis_config add column if not exists usar_reserva boolean;
alter table public.jarvis_config add column if not exists modo_atualizacoes text;
alter table public.jarvis_config add column if not exists verificar_ao_abrir boolean;
alter table public.jarvis_config add column if not exists tema text;
alter table public.jarvis_config add column if not exists cor_destaque text;
alter table public.jarvis_config add column if not exists sync_supabase boolean;
alter table public.jarvis_config add column if not exists sync_conversas boolean;
alter table public.jarvis_config add column if not exists modo_desenvolvedor boolean;

insert into public.jarvis_config (id, sensibilidade, microfone_nome, modo_amigo, palavra_ativacao, atualizado_em)
values (1, 3.0, '', true, 'jarvis', now())
on conflict (id) do nothing;

-- Defaults para linhas antigas (seed v1.3.0) que ficaram com as novas colunas nulas.
update public.jarvis_config set
    nome_usuario = coalesce(nome_usuario, ''),
    idioma = coalesce(idioma, 'pt-BR'),
    ganho_automatico = coalesce(ganho_automatico, true),
    avisar_sem_sinal = coalesce(avisar_sem_sinal, true),
    voz_perfil = coalesce(voz_perfil, 'masculina'),
    voz_velocidade = coalesce(voz_velocidade, 175),
    voz_volume = coalesce(voz_volume, 1.0),
    responder_em_voz_alta = coalesce(responder_em_voz_alta, true),
    plano_gemini = coalesce(plano_gemini, 'auto'),
    usar_reserva = coalesce(usar_reserva, true),
    modo_atualizacoes = coalesce(modo_atualizacoes, 'automatico'),
    verificar_ao_abrir = coalesce(verificar_ao_abrir, true),
    tema = coalesce(tema, 'escuro'),
    cor_destaque = coalesce(cor_destaque, '#00D4FF'),
    sync_supabase = coalesce(sync_supabase, true),
    sync_conversas = coalesce(sync_conversas, true),
    modo_desenvolvedor = coalesce(modo_desenvolvedor, false)
where id = 1;

-- Comandos enviados pelo painel para o Jarvis executar.
create table if not exists public.jarvis_comandos (
    id            bigint generated always as identity primary key,
    comando       text,
    status        text default 'pendente',
    resultado     text,
    criado_em     timestamptz default now(),
    executado_em  timestamptz
);

-- ----------------------------------------------------------------------------
-- Tabelas legadas (sincronização que o Jarvis já fazia + visão de memórias)
-- ----------------------------------------------------------------------------

create table if not exists public.jarvis_memories (
    id         bigint generated always as identity primary key,
    key        text,
    value      text,
    category   text,
    criado_em  timestamptz default now()
);

-- Chave única para o upsert de memórias (resolution=merge-duplicates).
create unique index if not exists jarvis_memories_key_unique
    on public.jarvis_memories (key);

create table if not exists public.jarvis_conversations (
    id         bigint generated always as identity primary key,
    role       text,
    content    text,
    criado_em  timestamptz default now()
);

create table if not exists public.jarvis_cognitive_artifacts (
    id         bigint generated always as identity primary key,
    type       text,
    title      text,
    content    text,
    format     text,
    criado_em  timestamptz default now()
);

create table if not exists public.jarvis_episodic_conversations (
    id           bigint generated always as identity primary key,
    role         text,
    content      text,
    intent_type  text,
    language     text,
    criado_em    timestamptz default now()
);

-- ----------------------------------------------------------------------------
-- Row Level Security: ligado em todas as tabelas
-- ----------------------------------------------------------------------------

alter table public.jarvis_status                  enable row level security;
alter table public.jarvis_eventos                 enable row level security;
alter table public.jarvis_config                  enable row level security;
alter table public.jarvis_comandos                enable row level security;
alter table public.jarvis_memories                enable row level security;
alter table public.jarvis_conversations           enable row level security;
alter table public.jarvis_cognitive_artifacts     enable row level security;
alter table public.jarvis_episodic_conversations  enable row level security;

-- ----------------------------------------------------------------------------
-- Políticas: só o administrador (e-mails do Ken) tem acesso total no painel
-- ----------------------------------------------------------------------------

drop policy if exists "painel acesso total" on public.jarvis_status;
create policy "painel acesso total" on public.jarvis_status
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_eventos;
create policy "painel acesso total" on public.jarvis_eventos
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_config;
create policy "painel acesso total" on public.jarvis_config
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_comandos;
create policy "painel acesso total" on public.jarvis_comandos
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_memories;
create policy "painel acesso total" on public.jarvis_memories
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_conversations;
create policy "painel acesso total" on public.jarvis_conversations
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_cognitive_artifacts;
create policy "painel acesso total" on public.jarvis_cognitive_artifacts
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

drop policy if exists "painel acesso total" on public.jarvis_episodic_conversations;
create policy "painel acesso total" on public.jarvis_episodic_conversations
    for all to authenticated
    using ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'))
    with check ((auth.jwt() ->> 'email') in ('seu-email@exemplo.com', 'seu-email-2@exemplo.com', 'seu-email-do-google@exemplo.com'));

-- ----------------------------------------------------------------------------
-- Políticas: Jarvis no PC (anon, sem login) = só o mínimo necessário
-- ----------------------------------------------------------------------------

-- Status: o aparelho publica (insert/update via upsert) e pode reler a linha.
drop policy if exists "jarvis publica status" on public.jarvis_status;
create policy "jarvis publica status" on public.jarvis_status
    for insert to anon with check (true);

drop policy if exists "jarvis atualiza status" on public.jarvis_status;
create policy "jarvis atualiza status" on public.jarvis_status
    for update to anon using (true) with check (true);

drop policy if exists "jarvis le status" on public.jarvis_status;
create policy "jarvis le status" on public.jarvis_status
    for select to anon using (true);

-- Eventos: o aparelho só escreve; ler exige login no painel.
drop policy if exists "jarvis registra evento" on public.jarvis_eventos;
create policy "jarvis registra evento" on public.jarvis_eventos
    for insert to anon with check (true);

-- Config: o aparelho só lê o que foi ajustado no painel.
drop policy if exists "jarvis le config" on public.jarvis_config;
create policy "jarvis le config" on public.jarvis_config
    for select to anon using (true);

-- Comandos: o aparelho lê os pendentes e marca concluido/falhou.
drop policy if exists "jarvis le comandos" on public.jarvis_comandos;
create policy "jarvis le comandos" on public.jarvis_comandos
    for select to anon using (true);

drop policy if exists "jarvis conclui comando" on public.jarvis_comandos;
create policy "jarvis conclui comando" on public.jarvis_comandos
    for update to anon using (true) with check (true);

-- Memórias: insert + update (upsert pela chave única). Ler exige login.
drop policy if exists "jarvis grava memoria" on public.jarvis_memories;
create policy "jarvis grava memoria" on public.jarvis_memories
    for insert to anon with check (true);

drop policy if exists "jarvis atualiza memoria" on public.jarvis_memories;
create policy "jarvis atualiza memoria" on public.jarvis_memories
    for update to anon using (true) with check (true);

-- Conversas/artefatos/episódicas: o aparelho só escreve; ler exige login.
drop policy if exists "jarvis grava conversa" on public.jarvis_conversations;
create policy "jarvis grava conversa" on public.jarvis_conversations
    for insert to anon with check (true);

drop policy if exists "jarvis grava artefato" on public.jarvis_cognitive_artifacts;
create policy "jarvis grava artefato" on public.jarvis_cognitive_artifacts
    for insert to anon with check (true);

drop policy if exists "jarvis grava episodica" on public.jarvis_episodic_conversations;
create policy "jarvis grava episodica" on public.jarvis_episodic_conversations
    for insert to anon with check (true);

-- Pronto! Próximo passo: Authentication (login) e copiar URL + chave anon.
-- Veja o passo a passo no README-DEPLOY.md.
