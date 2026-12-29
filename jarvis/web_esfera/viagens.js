/* Aba 'Viagens' na gaveta da Esfera (local-first, XSS-safe). */
(() => {
  window.ViagensUI = {
    async montar(corpo, api) {
      const { get, post, aviso, el, urlSegura } = api;
      corpo.replaceChildren(el('p', 'nota', 'Carregando planejador de viagens…'));
      let dados;
      try {
        dados = await get('/viagens');
      } catch (_) {
        corpo.replaceChildren(el('p', 'erro', 'Não consegui carregar o módulo de viagens agora.'));
        return;
      }

      const caixa = el('div', 'viagem-wrap');

      // --- Origem padrão ---
      const origBox = el('div', 'viagem-linha');
      const origInput = el('input', 'viagem-input');
      origInput.type = 'text';
      origInput.value = dados.origem_padrao || 'São Paulo';
      origInput.placeholder = 'Origem padrão (ex.: São Paulo)';
      origInput.setAttribute('aria-label', 'Cidade de origem padrão');
      const btnOrig = el('button', 'botao', 'Salvar origem');
      btnOrig.type = 'button';
      btnOrig.addEventListener('click', async () => {
        btnOrig.disabled = true;
        const r = await post('/viagens', { acao: 'origem', cidade: origInput.value.trim() });
        btnOrig.disabled = false;
        if (!r.ok) { aviso(r.erro || 'Não salvou.'); return; }
        origInput.value = r.origem_padrao || origInput.value;
        aviso(r.mensagem || 'Origem atualizada.');
      });
      origBox.append(origInput, btnOrig);

      // --- Consulta rápida + 4 modos ---
      const buscaInput = el('input', 'viagem-input');
      buscaInput.type = 'text';
      buscaInput.placeholder = 'Ex.: Rio de Janeiro dia 05/01, Lisboa 4 dias, ônibus Curitiba';
      buscaInput.setAttribute('aria-label', 'Destino e detalhes da viagem');

      const acoes = el('div', 'viagem-acoes');
      const resultado = el('div', 'viagem-resultado');
      resultado.hidden = true;

      const executar = async (acao, rotulo) => {
        const pedido = buscaInput.value.trim();
        if (!pedido) { aviso('Digite um destino primeiro.'); buscaInput.focus(); return; }
        resultado.hidden = false;
        resultado.replaceChildren(el('p', 'nota', `${rotulo}…`));
        acoes.querySelectorAll('button').forEach((b) => { b.disabled = true; });
        const r = await post('/viagens', { acao, pedido });
        acoes.querySelectorAll('button').forEach((b) => { b.disabled = false; });
        if (!r.ok) {
          resultado.replaceChildren(el('p', 'erro', r.erro || 'Não consegui consultar agora.'));
          return;
        }
        renderizarResultado(resultado, r, el, urlSegura);
        if (acao === 'buscar') {
          try {
            const atualizado = await get('/viagens');
            renderizarHistorico(listaSalvos, atualizado.planos || [], el, urlSegura);
          } catch (_) { /* ignora atualização silenciosa */ }
        }
      };

      const botoes = [
        ['buscar', 'Plano completo', true],
        ['melhor_data', 'Melhor data', false],
        ['checklist', 'Checklist', false],
        ['roteiro', 'Roteiro local', false],
      ];
      for (const [id, rotulo, forte] of botoes) {
        const b = el('button', forte ? 'botao forte' : 'botao', rotulo);
        b.type = 'button';
        b.addEventListener('click', () => executar(id, rotulo));
        acoes.append(b);
      }
      buscaInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); executar('buscar', 'Buscando plano'); }
      });

      // --- Provedores ativos ---
      const prov = dados.provedores || {};
      const statusTxt = [
        'Open-Meteo (clima)',
        'OSRM (ônibus)',
        'fast-flights (Google Flights)',
        prov.serpapi ? 'SerpApi ativo' : 'SerpApi opcional (.env)',
        prov.amadeus ? 'Amadeus ativo' : null,
      ].filter(Boolean).join(' · ');

      // --- Planos salvos ---
      const listaSalvos = el('ul', 'viagem-lista');
      renderizarHistorico(listaSalvos, dados.planos || [], el, urlSegura);

      caixa.append(
        el('h3', '', 'Origem padrão'),
        origBox,
        el('h3', '', 'Planejar viagem e aviação (local-first)'),
        buscaInput,
        acoes,
        resultado,
        el('p', 'nota', statusTxt),
        el('h3', '', 'Últimas consultas salvas'),
        listaSalvos,
      );
      corpo.replaceChildren(caixa);
    },
  };

  function renderizarResultado(box, r, el, urlSegura) {
    box.replaceChildren();
    if (r.titulo) box.append(el('b', 'viagem-res-titulo', r.titulo));
    if (r.resumo) box.append(el('pre', 'viagem-res-texto', r.resumo));
    if (Array.isArray(r.links) && r.links.length) {
      const bar = el('div', 'viagem-links');
      for (const lk of r.links.slice(0, 4)) {
        if (!urlSegura(lk.url)) continue;
        const a = el('a', 'cartao-link', `${lk.site} ↗`);
        a.href = lk.url.trim();
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        if (lk.badge) a.title = lk.badge;
        bar.append(a);
      }
      if (bar.children.length) box.append(bar);
    }
  }

  function renderizarHistorico(lista, planos, el, urlSegura) {
    lista.replaceChildren();
    if (!planos.length) {
      lista.append(el('li', 'nota', 'Nenhuma viagem salva ainda.'));
      return;
    }
    for (const p of planos) {
      const li = el('li', 'viagem-item');
      const info = el('div', '');
      const dataBr = p.data && p.data.length >= 10 ? `${p.data.slice(8, 10)}/${p.data.slice(5, 7)}` : (p.data || '');
      info.append(
        el('b', '', `${p.origem} → ${p.destino}`),
        el('small', '', [dataBr, p.companhia || p.modo, p.preco ? `R$ ${Number(p.preco).toFixed(0)}` : ''].filter(Boolean).join(' · ')),
      );
      li.append(info);
      if (urlSegura(p.url)) {
        const a = el('a', 'cartao-link', `${p.site || 'Abrir'} ↗`);
        a.href = p.url.trim();
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        li.append(a);
      }
      lista.append(li);
    }
  }
})();
