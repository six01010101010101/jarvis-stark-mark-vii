/* Painel Avatar & OS — Os 4 Pilares SQL locais em harmonia com a interface (100% DOM seguro). */
(() => {
  const safeText = (s, max = 360) => String(s || '').slice(0, max);

  function pill(el, cls, texto) {
    return el('span', `os-pill ${cls}`, texto);
  }

  async function montar(corpo, { get, post, aviso, el, token }) {
    corpo.replaceChildren(el('p', 'nota', 'Sincronizando os 4 pilares SQL locais…'));
    let data;
    try { data = await get('/os-pilares'); } catch (_) { data = null; }
    if (!data || !data.ok) {
      corpo.replaceChildren(el('p', 'erro', 'Não foi possível ler os 4 pilares locais agora.'));
      return;
    }

    const wrap = el('div', 'os-wrap');
    const av = (data.avatar && data.avatar.state) || {};
    const dist = (data.sql_distribution && data.sql_distribution.groups) || {};
    const audit = data.audit_chain || {};

    // Cabeçalho do Avatar vivo conectado ao SQL
    const hero = el('section', 'os-hero');
    const orb = el('div', 'os-avatar-sigil');
    orb.setAttribute('aria-hidden', 'true');
    const meta = el('div', 'os-hero-meta');
    meta.append(
      el('b', 'os-hero-nome', av.persona_name || 'Jarvis OS'),
      el('small', 'os-hero-sub', `Nível ${av.teaching_level || 1} · ${av.interactions_count || 0} interações · estado: ${av.mood || 'atento'}`),
      el('span', 'os-hero-topic', `Último foco: ${safeText(av.last_topic || 'pronto', 72)}`),
    );
    hero.append(orb, meta, pill(el, audit.intact ? 'ok' : 'errado', audit.intact ? `SHA-256 OK (${audit.entries || 0})` : 'Auditoria!'));
    wrap.append(hero);

    // Matriz SQL dos 4 Pilares
    const grid = el('div', 'os-grid');
    const defs = [
      ['visual_avatar', '1 · Visual & Avatar', 'Mídia, visão e ensino'],
      ['intellect_web', '2 · Intelecto & Web', 'Cache rápido e feed'],
      ['dynamic_ethics', '3 · Dinâmica & Ética', 'Discernimento e estilo'],
      ['security_gates', '4 · Permissões', 'Travas e auditoria'],
    ];
    for (const [key, titulo, desc] of defs) {
      const card = el('article', 'os-card');
      const total = (dist[key] && dist[key].total) || 0;
      card.append(el('small', '', titulo), el('strong', '', String(total)), el('span', '', desc));
      grid.append(card);
    }
    wrap.append(grid);

    // PILAR 1: Upload / Dropzone de Imagem & Vídeo + Ensinar Avatar
    const sec1 = el('section', 'os-sec');
    sec1.append(el('h3', '', 'Pilar 1 · Visão, Mídia e Avatar'));
    const drop = el('label', 'os-drop');
    const fileInput = el('input');
    fileInput.type = 'file';
    fileInput.accept = 'image/*,video/*';
    fileInput.hidden = true;
    const dropText = el('span', '', 'Arraste ou escolha imagem/vídeo para o Avatar reconhecer e aprender');
    drop.append(fileInput, dropText);

    const lessonInput = el('input', 'viagem-input');
    lessonInput.placeholder = 'Nota ou ensinamento para o Avatar fixar sobre esta mídia (opcional)';
    const out1 = el('div', 'os-out');

    async function enviarMidia(file) {
      if (!file) return;
      out1.replaceChildren(el('p', 'nota', `Analisando ${file.name}…`));
      const r = await fetch('/midia', {
        method: 'POST',
        headers: {
          'Content-Type': file.type || 'application/octet-stream',
          'X-Jarvis-Token': token,
          'X-Media-Name': encodeURIComponent(file.name).slice(0, 120),
          'X-Media-Lesson': encodeURIComponent(lessonInput.value.trim()).slice(0, 500),
        },
        body: file,
      }).then((x) => x.json()).catch(() => ({ ok: false, erro: 'Falha ao enviar mídia.' }));
      out1.replaceChildren();
      if (!r.ok) { out1.append(el('p', 'erro', r.erro || 'Mídia rejeitada.')); return; }
      out1.append(el('b', '', `${r.title} (${r.format})`), el('p', '', r.jarvis_teaching || r.visual_summary));
      lessonInput.value = '';
      aviso('Avatar assimilou a mídia no SQL.');
    }

    fileInput.addEventListener('change', () => enviarMidia(fileInput.files && fileInput.files[0]));
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('ativo'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('ativo'));
    drop.addEventListener('drop', (e) => {
      e.preventDefault(); drop.classList.remove('ativo');
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) enviarMidia(f);
    });

    // Alimentar Memória / API intelectual
    const feedRow = el('div', 'os-row');
    const feedTopic = el('input', 'viagem-input'); feedTopic.placeholder = 'Tema para ensinar / alimentar memória';
    const feedBtn = el('button', 'botao', 'Ensinar'); feedBtn.type = 'button';
    feedBtn.addEventListener('click', async () => {
      const tema = feedTopic.value.trim();
      const licao = lessonInput.value.trim();
      if (!tema || !licao) { aviso('Preencha tema e nota para ensinar.'); return; }
      const r = await post('/os-pilares', { acao: 'alimentar_memoria', tema, conteudo: licao, origem: 'avatar-ui' });
      await post('/os-pilares', { acao: 'ensinar_avatar', tema, licao });
      if (r.ok) { feedTopic.value = ''; lessonInput.value = ''; aviso('Memória SQL alimentada.'); montar(corpo, { get, post, aviso, el, token }); }
    });
    feedRow.append(feedTopic, feedBtn);
    sec1.append(drop, lessonInput, feedRow, out1);
    wrap.append(sec1);

    // PILAR 2: Busca Web Ultrarrápida
    const sec2 = el('section', 'os-sec');
    sec2.append(el('h3', '', 'Pilar 2 · Pesquisa Web Ultrarrápida'));
    const webRow = el('div', 'os-row');
    const webInput = el('input', 'viagem-input'); webInput.placeholder = 'Pesquisar na web + base local com cache SQL…';
    const webBtn = el('button', 'botao forte', 'Buscar'); webBtn.type = 'button';
    const out2 = el('div', 'os-out');
    webBtn.addEventListener('click', async () => {
      const consulta = webInput.value.trim();
      if (!consulta) return;
      webBtn.disabled = true; out2.replaceChildren(el('p', 'nota', 'Consultando cache SQL e web…'));
      const r = await post('/os-pilares', { acao: 'buscar_web', consulta });
      webBtn.disabled = false; out2.replaceChildren();
      if (!r.ok) { out2.append(el('p', 'erro', r.erro || 'Busca falhou.')); return; }
      const badge = r.cached ? `CACHE SQL · ${r.latency_ms} ms` : `WEB PARALELA · ${r.latency_ms} ms`;
      out2.append(pill(el, 'ok', badge), el('p', '', safeText(r.summary, 420)));
    });
    webRow.append(webInput, webBtn);
    sec2.append(webRow, out2);
    wrap.append(sec2);

    // PILAR 3: Conselheiro & Discernimento (Certo / Errado / Piada)
    const sec3 = el('section', 'os-sec');
    sec3.append(el('h3', '', 'Pilar 3 · Conselheiro & Discernimento'));
    const ethRow = el('div', 'os-row');
    const ethInput = el('input', 'viagem-input'); ethInput.placeholder = 'Teste uma ideia: o Jarvis diz se está certo ou errado…';
    const ethBtn = el('button', 'botao', 'Analisar'); ethBtn.type = 'button';
    const jokeBtn = el('button', 'botao', 'Piada'); jokeBtn.type = 'button';
    const out3 = el('div', 'os-out');
    ethBtn.addEventListener('click', async () => {
      const texto = ethInput.value.trim();
      if (!texto) return;
      const r = await post('/os-pilares', { acao: 'discernir', texto });
      out3.replaceChildren();
      if (!r.ok) { out3.append(el('p', 'erro', r.erro || 'Erro ao analisar.')); return; }
      out3.append(pill(el, r.verdict, String(r.verdict || '').toUpperCase()), el('p', '', r.reasoning), el('small', 'nota', r.advice));
    });
    jokeBtn.addEventListener('click', async () => {
      const r = await post('/os-pilares', { acao: 'piada' });
      out3.replaceChildren(el('p', '', r.joke || 'Sem piada agora.'));
    });
    ethRow.append(ethInput, ethBtn, jokeBtn);
    sec3.append(ethRow, out3);
    wrap.append(sec3);

    // PILAR 4: Governança e Permissões de Ações Perigosas
    const sec4 = el('section', 'os-sec');
    sec4.append(el('h3', '', 'Pilar 4 · Permissões & Blindagem'));
    const permRow = el('div', 'os-row');
    const permInput = el('input', 'viagem-input'); permInput.placeholder = 'Simular comando para checar permissão/bloqueio…';
    const permBtn = el('button', 'botao', 'Checar risco'); permBtn.type = 'button';
    permBtn.addEventListener('click', async () => {
      const alvo = permInput.value.trim();
      if (!alvo) return;
      const r = await post('/os-pilares', { acao: 'avaliar_permissao', chave: 'simulador', alvo });
      if (r.ok) { permInput.value = ''; montar(corpo, { get, post, aviso, el, token }); }
    });
    permRow.append(permInput, permBtn);
    sec4.append(permRow);

    const plist = el('ul', 'os-list');
    for (const g of data.permissions_recent || []) {
      const li = el('li', 'os-perm-item');
      const info = el('div', '');
      info.append(el('b', '', safeText(g.target_summary, 70)), el('small', 'nota', `${g.risk_level} · ${g.reason || g.decision}`));
      const ctrls = el('div', 'os-perm-ctrls');
      ctrls.append(pill(el, g.decision === 'approved' ? 'ok' : (g.decision === 'blocked' ? 'errado' : 'atencao'), g.decision));
      if (g.decision === 'pending') {
        const okb = el('button', 'botao', 'Aprovar'); okb.type = 'button';
        okb.addEventListener('click', async () => { await post('/os-pilares', { acao: 'aprovar_permissao', id: g.id }); montar(corpo, { get, post, aviso, el, token }); });
        const nob = el('button', 'botao perigo', 'Negar'); nob.type = 'button';
        nob.addEventListener('click', async () => { await post('/os-pilares', { acao: 'negar_permissao', id: g.id }); montar(corpo, { get, post, aviso, el, token }); });
        ctrls.append(okb, nob);
      }
      li.append(info, ctrls);
      plist.append(li);
    }
    if (!plist.children.length) plist.append(el('li', 'nota', 'Nenhuma ação sensível registrada ainda.'));
    sec4.append(plist);
    wrap.append(sec4);

    corpo.replaceChildren(wrap);
  }

  window.AvatarOSUI = { montar };
})();
