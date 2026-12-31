/* Tela do Jarvis (v1.7.0). Teclas: espaço (segurar) fala, T digita, N conversa nova, H conversa escrita,
   G engrenagem, F tela cheia, Esc para. Tudo também pelo mouse, no dock. */
(() => {
  const token = document.querySelector('meta[name="jarvis-token"]').content;
  const $ = (id) => document.getElementById(id);
  const JSONH = { 'Content-Type': 'application/json', 'X-Jarvis-Token': token };
  const post = (rota, corpo = {}) =>
    fetch(rota, { method: 'POST', headers: JSONH, body: JSON.stringify(corpo) }).then((r) => r.json()).catch(() => ({ ok: false }));
  const get = (rota) => fetch(`${rota}?t=${encodeURIComponent(token)}`).then((r) => r.json());
  const el = (tag, cls, texto) => { const e = document.createElement(tag); if (cls) e.className = cls; if (texto != null) e.textContent = texto; return e; };
  const NOMES = { espera: 'em espera', pausado: 'pausado · diga "Jarvis Open"', ouvindo: 'ouvindo', pensando: 'pensando', falando: 'respondendo', gravando: 'ouvindo você', offline: 'desconectado' };
  const ICONES = {
    moeda: '<path d="M12 3v18M16.5 7.5C16 6 14.3 5 12 5c-2.8 0-4.5 1.4-4.5 3.2 0 4.3 9 2.2 9 6.6 0 1.9-1.8 3.2-4.5 3.2-2.4 0-4.2-1-4.7-2.7"/>',
    cripto: '<path d="M9 5v14M13 5v2M13 17v2M7 7h7a3 3 0 0 1 0 6H7m0 0h8a3 3 0 0 1 0 6H7"/>',
    bolsa: '<path d="M3 17l6-6 4 4 8-8M15 7h6v6"/>',
    funil: '<path d="M3 4h18l-7 8v6l-4 2v-8z"/>',
    alerta: '<path d="M12 3l10 18H2zM12 10v5M12 18h.01"/>',
    ia: '<path d="M12 3v3M8 6h8a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V9a3 3 0 0 1 3-3zM9.5 11h.01M14.5 11h.01M9.5 14.5h5"/>',
    aviao: '<path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z"/>',
    onibus: '<path d="M6 17h12M6 17v2m12-2v2M5 17V7a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v10M5 11h14M8.5 14h.01M15.5 14h.01"/>',
    clima: '<path d="M12 4v2m0 12v2M4 12h2m12 0h2m-2.3-5.7-1.4 1.4M7.7 16.3l-1.4 1.4m11.4 0-1.4-1.4M7.7 7.7 6.3 6.3M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z"/>',
    viagem: '<path d="M12 21s-6-5.2-6-10a6 6 0 1 1 12 0c0 4.8-6 10-6 10zM12 11.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"/>',
  };
  const urlSegura = (u) => typeof u === 'string' && /^https:\/\/[^\s]+$/i.test(u.trim());
  function preencherComLinks(container, texto) {
    const partes = String(texto || '').split(/(https:\/\/[^\s]+)/gi);
    for (const p of partes) {
      if (urlSegura(p)) {
        const a = el('a', 'chat-link', p.length > 56 ? `${p.slice(0, 53)}…` : p);
        a.href = p; a.target = '_blank'; a.rel = 'noopener noreferrer';
        container.append(a);
      } else if (p) {
        container.append(document.createTextNode(p));
      }
    }
  }
  let estado = 'espera', legendasLigadas = false;

  Esfera.iniciar($('esfera'));

  function definirEstado(e) {
    const antes = estado;
    estado = e;
    document.body.dataset.estado = e;
    $('estado').textContent = NOMES[e] || e;
    Esfera.definirEstado(e === 'gravando' ? 'ouvindo' : (e === 'pausado' ? 'espera' : e));
    if (e === 'falando' && antes !== 'falando') comecarLegenda();
    if (antes === 'falando' && e !== 'falando') terminarLegenda();
  }

  // ---------------------------------------------------------------- relógio

  // ----------------------------------------------------------- eventos ao vivo
  function conectar() {
    const es = new EventSource(`/eventos?t=${encodeURIComponent(token)}`);
    es.onopen = () => { if (estado === 'offline') definirEstado('espera'); };
    es.onmessage = (ev) => { try { tratar(JSON.parse(ev.data)); } catch (_) { /* evento inválido */ } };
    es.onerror = () => { if (es.readyState === EventSource.CLOSED) { definirEstado('offline'); setTimeout(conectar, 3000); } };
  }
  function tratar(ev) {
    switch (ev.tipo) {
      case 'estado': if (estado !== 'gravando') definirEstado(ev.estado); break;
      case 'nivel': if (estado !== 'falando') Esfera.definirNivel(ev.nivel); break;
      case 'pergunta': if (recente(ev) && legendasLigadas) mostrarPergunta(ev.texto); registrar('voce', ev.texto); break;
      case 'resposta': if (recente(ev)) prepararLegenda(ev.texto); registrar('jarvis', ev.texto); break;
      case 'cartoes': mostrarCartoes(ev.itens || []); break;
      case 'aviso': aviso(ev.texto); break;
      case 'ferramenta': mostrarFerramenta(ev.rotulo); break;
      case 'tempo': registrarTempo(ev.segundos); break;
      case 'aparencia': aplicarAparencia(ev); break;
      case 'fechar': window.close(); break;
      default: break;
    }
  }
  const recente = (ev) => !ev.em || Date.now() / 1000 - ev.em < 20;
  function aplicarAparencia(a) {
    if (!a) return;
    Esfera.aparencia(a);
    if (a.cor) document.documentElement.style.setProperty('--destaque', a.cor);
    if (typeof a.legendas === 'boolean') legendasLigadas = a.legendas;
  }

  // ------------------------------------------------------------------ pergunta
  let tPergunta;
  function mostrarPergunta(texto) {
    if (!texto) return;
    $('pergunta-texto').textContent = texto.length > 110 ? `${texto.slice(0, 108)}…` : texto;
    $('pergunta').hidden = false;
    requestAnimationFrame(() => $('pergunta').classList.add('visivel'));
    clearTimeout(tPergunta);
    tPergunta = setTimeout(() => $('pergunta').classList.remove('visivel'), 15000);
  }

  // --------------------------------------------- legenda (palavra por palavra)
  let palavras = [], tLegenda, tSome;
  function prepararLegenda(texto) {
    palavras = legendasLigadas && texto ? texto.replace(/[*_#`>]/g, '').split(/\s+/).filter(Boolean) : [];
    if (estado === 'falando') comecarLegenda();
  }
  function comecarLegenda() {
    clearInterval(tLegenda); clearTimeout(tSome);
    const caixa = $('legenda');
    if (!palavras.length) return;
    let i = 0;
    caixa.classList.add('visivel');
    tLegenda = setInterval(() => {
      i = Math.min(palavras.length, i + 1);
      caixa.textContent = palavras.slice(Math.max(0, i - 22), i).join(' ');
      if (i >= palavras.length) clearInterval(tLegenda);
    }, 340);
  }
  function terminarLegenda() {
    clearInterval(tLegenda);
    if (palavras.length) $('legenda').textContent = palavras.slice(-22).join(' ');
    palavras = [];
    tSome = setTimeout(() => $('legenda').classList.remove('visivel'), 2600);
  }

  // ------------------------------------------------------------------- cartões
  function mostrarCartoes(itens) {
    const caixa = $('cartoes');
    for (const it of itens.slice(0, 4)) {
      const det = it.detalhe || '';
      const temLink = urlSegura(it.url);
      const c = el('article', `cartao corte ${det.startsWith('▲') ? 'alta' : det.startsWith('▼') ? 'baixa' : ''}`);
      c.innerHTML = `<header><svg viewBox="0 0 24 24" aria-hidden="true">${ICONES[it.icone] || ICONES.bolsa}</svg><span></span></header><strong></strong><small></small>`;
      c.querySelector('header span').textContent = it.nome || '';
      c.querySelector('strong').textContent = it.valor || '';
      c.querySelector('small').textContent = det;
      if (temLink) {
        const a = el('a', 'cartao-link', (it.cta || 'Abrir site') + ' ↗');
        a.href = it.url.trim(); a.target = '_blank'; a.rel = 'noopener noreferrer';
        c.append(a);
      }
      caixa.prepend(c);
      requestAnimationFrame(() => c.classList.add('visivel'));
      setTimeout(() => { c.classList.remove('visivel'); setTimeout(() => c.remove(), 500); }, temLink ? 90000 : 40000);
    }
    while (caixa.children.length > 4) caixa.lastElementChild.remove();
  }

  // ------------------------------------------------------------------ conversa
  // O que o Claude está usando agora ("Pesquisando na web"): aparece no lugar do estado enquanto ele pensa.
  function mostrarFerramenta(rotulo) {
    if (!rotulo) return;
    if (estado === 'pensando' && !rotulo.includes('https://')) $('estado').textContent = rotulo;
    const li = el('li', 'ferramenta');
    const p = el('p', '');
    p.append(document.createTextNode('↳ '));
    preencherComLinks(p, rotulo);
    li.append(p);
    $('conversa').append(li);
  }
  function registrar(quem, texto) {
    if (!texto) return;
    const li = el('li', quem);
    const p = el('p', '');
    preencherComLinks(p, texto);
    li.append(el('b', '', quem === 'voce' ? 'Você' : 'Jarvis'), p);
    const lista = $('conversa');
    lista.append(li);
    while (lista.children.length > 60) lista.firstElementChild.remove();
    lista.scrollTop = lista.scrollHeight;
  }
  function registrarTempo(seg) {
    const ultimo = $('conversa').lastElementChild;
    if (!ultimo || ultimo.querySelector('.tempo')) return;
    ultimo.append(el('small', 'tempo', `começou a responder em ${String(seg).replace('.', ',')} s`));
  }

  let tAviso;
  function aviso(texto) {
    const a = $('aviso');
    a.textContent = texto; a.hidden = false;
    requestAnimationFrame(() => a.classList.add('visivel'));
    clearTimeout(tAviso);
    tAviso = setTimeout(() => { a.classList.remove('visivel'); setTimeout(() => { a.hidden = true; }, 300); }, 3000);
  }

  // ------------------------------------------------- segurar para falar
  let gravador = null, pedacos = [], fluxo = null, limite = null, soltar = null, analisador = null, segurando = false;
  async function abrirMicrofone() {
    if (fluxo && fluxo.active) return fluxo;
    fluxo = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    const ac = new AudioContext();
    analisador = ac.createAnalyser(); analisador.fftSize = 512;
    ac.createMediaStreamSource(fluxo).connect(analisador);
    fluxo.ac = ac;
    return fluxo;
  }
  function fecharMicrofoneDepois() {
    clearTimeout(soltar);
    soltar = setTimeout(() => {
      if (gravador || !fluxo) return;
      fluxo.getTracks().forEach((t) => t.stop()); fluxo.ac?.close(); fluxo = null; analisador = null;
    }, 120000);
  }
  function medirMicrofone() {
    if (!gravador || !analisador) return;
    const dados = new Uint8Array(analisador.fftSize);
    analisador.getByteTimeDomainData(dados);
    let soma = 0;
    for (const v of dados) { const d = (v - 128) / 128; soma += d * d; }
    Esfera.definirNivel(Math.min(1, Math.sqrt(soma / dados.length) * 6));
    requestAnimationFrame(medirMicrofone);
  }
  let inicioToque = 0, descartar = false, estadoAoSegurar = 'espera', toqueTratado = false;
  function ativarPorToque() {
    if (toqueTratado) return;
    toqueTratado = true;
    post('/gravando', { ativo: false });
    if (estadoAoSegurar === 'pausado') {
      definirEstado('pausado');
      aviso('Jarvis pausado. Diga "Jarvis Open" para voltar.');
      return;
    }
    if (estadoAoSegurar === 'falando' || estadoAoSegurar === 'pensando') {
      definirEstado('espera');
      return;
    }
    definirEstado('ouvindo');
    post('/texto', { texto: 'jarvis' });
  }
  async function comecarGravacao() {
    if (gravador) return;
    if (estadoAoSegurar === 'falando' || estadoAoSegurar === 'pensando') post('/parar');
    try { await abrirMicrofone(); } catch (_) {
      if (!descartar) aviso('Libere o microfone para esta janela.');
      segurando = false;
      return;
    }
    if (!segurando) return;
    pedacos = [];
    post('/gravando', { ativo: true });
    const tipo = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
    gravador = new MediaRecorder(fluxo, { mimeType: tipo, audioBitsPerSecond: 32000 });
    gravador.ondataavailable = (e) => { if (e.data.size) pedacos.push(e.data); };
    gravador.onstop = enviarGravacao;
    gravador.start(60);
    definirEstado('gravando');
    medirMicrofone();
    limite = setTimeout(pararGravacao, 30000);
  }
  function pararGravacao() {
    clearTimeout(limite);
    if (gravador && gravador.state !== 'inactive') {
      try { gravador.requestData(); } catch (_) { /* já encerrando */ }
      gravador.stop();
    }
  }
  async function enviarGravacao() {
    const blob = new Blob(pedacos, { type: 'audio/webm' });
    gravador = null; pedacos = [];
    fecharMicrofoneDepois();
    if (descartar) { ativarPorToque(); return; }
    if (blob.size < 800) { post('/gravando', { ativo: false }); definirEstado('espera'); aviso('Fale enquanto segura o espaço ou dê um toque rápido.'); return; }
    definirEstado('pensando');
    const r = await fetch('/voz', { method: 'POST', headers: { 'Content-Type': 'audio/webm', 'X-Jarvis-Token': token }, body: blob })
      .then((x) => x.json()).catch(() => ({ ok: false }));
    if (!r.ok) { definirEstado('espera'); aviso('Não consegui transcrever agora.'); }
    else if (!r.texto) { definirEstado('espera'); aviso('Não entendi. Tenta de novo?'); }
  }
  // Toque curto (< 240 ms): ativa o Jarvis se estiver em espera (ou interrompe se estiver falando); segurar grava.
  const segurar = () => {
    if (!segurando) {
      segurando = true;
      estadoAoSegurar = estado;
      inicioToque = performance.now();
      descartar = false;
      toqueTratado = false;
      comecarGravacao();
    }
  };
  const largar = () => {
    if (segurando) {
      segurando = false;
      descartar = performance.now() - inicioToque < 240;
      if (gravador && gravador.state !== 'inactive') {
        pararGravacao();
      } else if (descartar) {
        ativarPorToque();
      }
    }
  };
  $('btn-mic').addEventListener('pointerdown', (e) => { e.preventDefault(); $('btn-mic').setPointerCapture(e.pointerId); segurar(); });
  $('btn-mic').addEventListener('pointerup', largar);
  $('btn-mic').addEventListener('pointercancel', largar);

  // ------------------------------------------------------------------- digitar
  function abrirDigitar() { $('digitar').hidden = false; $('digitar-texto').focus(); }
  $('digitar').addEventListener('submit', (e) => {
    e.preventDefault();
    const texto = $('digitar-texto').value.trim();
    if (!texto) return;
    $('digitar-texto').value = '';
    $('digitar').hidden = true;
    definirEstado('pensando');
    post('/texto', { texto });
  });
  $('digitar-texto').addEventListener('keydown', (e) => { if (e.key === 'Escape') { $('digitar').hidden = true; e.stopPropagation(); } });

  async function novaConversa() {
    await post('/nova');
    $('conversa').replaceChildren();
    $('pergunta').classList.remove('visivel');
    $('legenda').classList.remove('visivel');
    aviso('Conversa nova.');
  }
  const alternarDetalhes = () => { $('detalhes').hidden = !$('detalhes').hidden; };
  $('btn-digitar').addEventListener('click', abrirDigitar);
  $('btn-nova').addEventListener('click', novaConversa);
  if ($('btn-os')) $('btn-os').addEventListener('click', () => { abaAtual = 'os'; abrirAjustes(); });
  $('btn-detalhes').addEventListener('click', alternarDetalhes);

  // ------------------------------------------------------------------- teclado
  const ocupado = (e) => ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || !$('ajustes').hidden;
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('ajustes').hidden) { fecharAjustes(); return; }
    if (ocupado(e)) return;
    if (e.code === 'Space') { e.preventDefault(); if (!e.repeat) segurar(); return; }
    const k = e.key.toLowerCase();
    if (k === 't') { e.preventDefault(); abrirDigitar(); }
    else if (k === 'n') novaConversa();
    else if (k === 'h') alternarDetalhes();
    else if (k === 'o') { abaAtual = 'os'; abrirAjustes(); }
    else if (k === 'g') abrirAjustes();
    else if (k === 'f') { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {}); }
    else if (k === 'escape') post('/parar');
  });
  addEventListener('keyup', (e) => { if (e.code === 'Space') largar(); });
  addEventListener('blur', largar);

  // ======================================================= engrenagem (gaveta)
  let config = null, abaAtual = 'geral', tStatus;
  const ABAS = [['geral', 'Visão geral'], ['os', 'Avatar & OS'], ['viagens', 'Viagens'], ['dev', 'Dev & QA']];
  async function abrirAjustes() {
    $('ajustes').hidden = false;
    requestAnimationFrame(() => $('ajustes').classList.add('aberta'));
    try { config = await get('/config'); } catch (_) { aviso('Não consegui carregar as configurações.'); return; }
    montarAbas();
    mostrarAba(abaAtual);
  }
  function fecharAjustes() {
    $('ajustes').classList.remove('aberta');
    clearInterval(tStatus);
    setTimeout(() => { $('ajustes').hidden = true; }, 250);
  }
  $('engrenagem').addEventListener('click', abrirAjustes);
  $('ajustes-fechar').addEventListener('click', fecharAjustes);

  function montarAbas() {
    const abas = [...ABAS, ...config.secoes.map((s) => [s.id, s.titulo]), ['sistema', 'Sistema']];
    const nav = $('abas');
    if (!nav.dataset.roda) {
      nav.dataset.roda = '1';
      nav.addEventListener('wheel', (e) => { if (e.deltaY) { e.preventDefault(); nav.scrollLeft += e.deltaY; } }, { passive: false });
    }
    nav.replaceChildren();
    for (const [id, titulo] of abas) {
      const b = el('button', 'aba', titulo);
      b.type = 'button'; b.setAttribute('role', 'tab'); b.dataset.aba = id;
      b.addEventListener('click', () => mostrarAba(id));
      nav.append(b);
    }
  }
  function mostrarAba(id) {
    abaAtual = id;
    clearInterval(tStatus);
    $('abas').querySelectorAll('.aba').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.aba === id)));
    const corpo = $('ajustes-corpo');
    corpo.replaceChildren();
    if (id === 'geral') { montarGeral(corpo); tStatus = setInterval(() => montarGeral(corpo), 5000); return; }
    if (id === 'os' && window.AvatarOSUI) { window.AvatarOSUI.montar(corpo, { get, post, aviso, el, token }); return; }
    if (id === 'viagens' && window.ViagensUI) { window.ViagensUI.montar(corpo, { get, post, aviso, el, urlSegura }); return; }
    if (id === 'dev' && window.DevPanelUI) { window.DevPanelUI.montar(corpo, { get, post, aviso, el }); return; }
    if (id === 'sistema') { montarSistema(corpo); return; }
    const secao = config.secoes.find((s) => s.id === id);
    if (id === 'voz') montarEstilos(corpo);
    for (const campo of secao.campos) if (campo.tipo !== 'estilo') corpo.append(montarCampo(campo));
  }

  async function montarGeral(corpo) {
    let s;
    try { s = await get('/status'); } catch (_) { return; }
    $('ajustes-versao').textContent = `versão ${s.versao}`;
    aplicarAparencia(s.aparencia);
    const grade = el('div', 'grade');
    const item = (rotulo, valor) => { const d = el('div', 'info'); d.append(el('small', '', rotulo), el('b', '', valor || '—')); grade.append(d); };
    item('Agora', NOMES[s.estado] || s.estado);
    item('Microfone', s.microfone);
    item('Inteligência', [s.ia, s.plano && `plano ${s.plano}`].filter(Boolean).join(' · '));
    item('Voz', s.voz);
    item('Cérebro', s.agente);
    item('Última resposta', s.tempo_ultimo != null ? `começou em ${String(s.tempo_ultimo).replace('.', ',')} s` : '');
    item('Média', s.tempo_medio != null ? `${String(s.tempo_medio).replace('.', ',')} s` : '');
    item('Último pedido', s.ultimo_comando);
    const lista = el('ul', 'servicos');
    for (const sv of s.servicos || []) {
      const li = el('li', sv.ok === true ? 'ok' : sv.ok === false ? 'fora' : '');
      li.append(el('i'), el('span', '', sv.nome), el('small', '', sv.detalhe));
      lista.append(li);
    }
    const blocos = [grade, el('h3', '', 'Serviços do escritório'), lista];
    if (s.erros) blocos.push(el('p', 'erro', s.erros));
    const el11 = s.elevenlabs || {};   // sem poluição: a nota só aparece quando há custo a acompanhar
    if (el11.ativo) blocos.push(el('p', 'nota', `Voz ElevenLabs ligada: ${el11.usado_mes} de ${el11.teto_mes} caracteres no mês.`));
    corpo.replaceChildren(...blocos);
  }

  function montarEstilos(corpo) {
    const atual = config.valores['voz_do_jarvis.estilo'];
    const grade = el('div', 'estilos');
    for (const [id, e] of Object.entries(config.estilos)) {
      const c = el('div', `estilo corte ${id === atual ? 'ativo' : ''}`);
      c.append(el('b', '', e.nome), el('small', '', e.descricao));
      const linha = el('div', 'estilo-botoes');
      const ouvir = el('button', 'botao', 'Ouvir'); ouvir.type = 'button';
      ouvir.addEventListener('click', () => post('/ouvir-voz', { estilo: id }));
      const usar = el('button', 'botao forte', id === atual ? 'Em uso' : 'Usar'); usar.type = 'button';
      usar.addEventListener('click', () => salvar('voz_do_jarvis.estilo', id, true));
      linha.append(ouvir, usar);
      c.append(linha);
      grade.append(c);
    }
    corpo.append(el('h3', '', 'Variedade Jarvis'), grade, el('h3', '', 'Ajuste fino'));
  }

  function montarCampo(campo) {
    const valor = config.valores[campo.chave];
    const linha = el('label', `campo campo-${campo.tipo}`);
    const topo = el('span', 'campo-topo');
    topo.append(el('span', 'campo-rotulo', campo.rotulo));
    linha.append(topo);
    let entrada;
    if (campo.tipo === 'liga') {
      entrada = el('input'); entrada.type = 'checkbox'; entrada.checked = !!valor; entrada.className = 'chave';
      entrada.addEventListener('change', () => salvar(campo.chave, entrada.checked));
      topo.append(entrada);
    } else if (campo.tipo === 'faixa') {
      const saida = el('output', '', formatar(valor, campo));
      topo.append(saida);
      entrada = el('input'); entrada.type = 'range';
      entrada.min = campo.min; entrada.max = campo.max; entrada.step = campo.passo; entrada.value = valor ?? campo.min;
      // o trilho fica vermelho até o ponto escolhido
      const pintar = () => entrada.style.setProperty('--p', `${((+entrada.value - campo.min) / ((campo.max - campo.min) || 1)) * 100}%`);
      pintar();
      let tSalvar;
      entrada.addEventListener('input', () => { pintar(); saida.textContent = formatar(+entrada.value, campo); clearTimeout(tSalvar); tSalvar = setTimeout(() => salvar(campo.chave, +entrada.value), 350); });
      linha.append(entrada);
    } else if (['voz', 'microfone', 'opcoes'].includes(campo.tipo)) {
      entrada = el('select');
      const opcoes = campo.tipo === 'voz' ? config.vozes.map((v) => [v.id, v.nome])
        : campo.tipo === 'microfone' ? config.microfones.map((m) => [String(m.indice), m.nome]) : campo.opcoes;
      for (const [v, t] of opcoes) { const o = el('option', '', t); o.value = v; o.selected = String(valor) === String(v); entrada.append(o); }
      entrada.addEventListener('change', () => salvar(campo.chave, campo.tipo === 'microfone' ? +entrada.value : entrada.value, campo.tipo === 'voz'));
      linha.append(entrada);
    } else if (campo.tipo === 'texto') {
      entrada = el('input'); entrada.type = 'text'; entrada.value = valor ?? ''; entrada.maxLength = campo.max || 60;
      entrada.addEventListener('change', () => salvar(campo.chave, entrada.value));
      linha.append(entrada);
    } else if (campo.tipo === 'cor') {
      entrada = el('input'); entrada.type = 'color'; entrada.value = valor || '#E0162B';
      entrada.addEventListener('change', () => salvar(campo.chave, entrada.value));
      topo.append(entrada);
    } else {
      topo.append(el('b', 'campo-valor', valor == null ? '—' : String(valor)));
    }
    if (campo.ajuda) linha.append(el('small', 'campo-ajuda', campo.ajuda));
    return linha;
  }
  function formatar(v, campo) {
    if (v == null) return '—';
    if (campo.unidade === '%') return `${Math.round(v * 100)}%`;
    const n = Number.isInteger(+v) ? String(v) : (+v).toFixed(2).replace('.', ',');
    return campo.unidade ? `${n} ${campo.unidade}` : n;
  }
  async function salvar(chave, valor, remontar = false) {
    const r = await post('/config', { chave, valor });
    if (!r.ok) { aviso(r.erro || 'Não salvou.'); return; }
    Object.assign(config.valores, r.valores || {});
    aviso('Salvo.');
    if (remontar || chave === 'voz_do_jarvis.estilo') mostrarAba(abaAtual);
  }

  function montarSistema(corpo) {
    corpo.append(el('h3', '', 'Ações'));
    const msg = el('p', 'nota');
    for (const [nome, rotulo, ajuda] of config.acoes) {
      const linha = el('div', 'acao');
      const b = el('button', `botao ${nome === 'encerrar' ? 'perigo' : ''}`, rotulo); b.type = 'button';
      b.addEventListener('click', async () => {
        b.disabled = true; msg.textContent = nome === 'testar_microfone' ? 'Fale agora…' : '';
        const r = await post('/acao', { nome });
        b.disabled = false; msg.textContent = r.mensagem || (r.ok ? 'Feito.' : 'Não deu certo.');
      });
      linha.append(b, el('small', '', ajuda));
      corpo.append(linha);
    }
    corpo.append(msg, el('h3', '', 'Atalhos'));
    const atalhos = el('dl', 'atalhos');
    for (const [k, d] of [['Espaço', 'tocar ativa · segurar fala'], ['T', 'digitar'], ['N', 'conversa nova'], ['H', 'conversa escrita'], ['G', 'esta engrenagem'], ['F', 'tela cheia'], ['Esc', 'parar a fala']]) {
      atalhos.append(el('dt', '', k), el('dd', '', d));
    }
    corpo.append(atalhos, el('p', 'nota', 'Tudo roda neste PC. A janela só aceita comandos dela mesma (com chave de sessão).'));
  }

  // --------------------------------------------------- dock e dica com o mouse
  // Só a esfera na tela: topo e controles aparecem ao mexer o mouse (e nos primeiros segundos).
  let tMouse;
  const mostrarControles = (ms = 3000) => {
    document.body.classList.add('mexendo');
    clearTimeout(tMouse);
    tMouse = setTimeout(() => document.body.classList.remove('mexendo'), ms);
  };
  addEventListener('mousemove', () => mostrarControles());
  mostrarControles(7000);

  get('/status').then((s) => { aplicarAparencia(s.aparencia); $('ajustes-versao').textContent = `versão ${s.versao}`; }).catch(() => {});
  conectar();
})();
