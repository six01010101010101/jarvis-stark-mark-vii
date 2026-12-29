/* Aba 'Dev & QA' na gaveta da Esfera (Agentes de Código, Modos de Ambiente e Benchmark QA — XSS-safe). */
(() => {
  window.DevPanelUI = {
    async montar(corpo, api) {
      const { get, post, aviso, el } = api;
      corpo.replaceChildren(el('p', 'nota', 'Carregando painel Dev & QA…'));
      let dados;
      try {
        dados = await get('/dev');
      } catch (_) {
        corpo.replaceChildren(el('p', 'erro', 'Não consegui carregar o painel Dev & QA agora.'));
        return;
      }

      const wrap = el('div', 'viagem-wrap');
      const saida = el('div', 'viagem-resultado');
      saida.hidden = true;

      const mostrarSaida = (titulo, texto, erro = false) => {
        saida.hidden = false;
        saida.replaceChildren();
        if (titulo) saida.append(el('b', 'viagem-res-titulo', titulo));
        saida.append(el(erro ? 'p' : 'pre', erro ? 'erro' : 'viagem-res-texto', texto));
      };

      // --- 1. Inventário de agentes instalados ---
      const listaAg = el('ul', 'servicos');
      const agentes = dados.agentes || [];
      for (const a of agentes) {
        const li = el('li', a.instalado ? 'ok' : 'fora');
        li.append(el('i'), el('span', '', a.nome), el('small', '', a.detalhe));
        listaAg.append(li);
      }

      // --- 2. Disparar agente de código ---
      const selAg = el('select', 'viagem-input');
      selAg.setAttribute('aria-label', 'Agente de código');
      for (const a of agentes.filter((x) => x.instalado)) {
        const opt = el('option', '', `${a.nome} (${a.detalhe})`);
        opt.value = a.id;
        selAg.append(opt);
      }
      if (!selAg.options.length) {
        const opt = el('option', '', 'Antigravity');
        opt.value = 'antigravity';
        selAg.append(opt);
      }

      const inpProj = el('input', 'viagem-input');
      inpProj.type = 'text';
      inpProj.placeholder = 'Projeto opcional (ex.: Jarvis, Agencia — vazio cria novo)';
      inpProj.setAttribute('aria-label', 'Projeto alvo');

      const inpTarefa = el('input', 'viagem-input');
      inpTarefa.type = 'text';
      inpTarefa.placeholder = 'Ex.: cria um site de barbearia moderno com formulário';
      inpTarefa.setAttribute('aria-label', 'Tarefa de código ou site');

      const btnExec = el('button', 'botao forte', 'Abrir e executar no agente');
      btnExec.type = 'button';
      const dispararCodigo = async () => {
        const tarefa = inpTarefa.value.trim();
        if (!tarefa) { aviso('Descreva a tarefa de código ou site.'); inpTarefa.focus(); return; }
        btnExec.disabled = true;
        mostrarSaida('Executando…', `Preparando ${selAg.value}…`);
        const r = await post('/dev', { acao: 'codigo', agente: selAg.value, projeto: inpProj.value.trim(), tarefa });
        btnExec.disabled = false;
        if (!r.ok) { mostrarSaida('Bloqueado / Erro', r.erro || 'Não executou.', true); return; }
        mostrarSaida(r.titulo || 'Disparado', r.resumo || 'Feito.');
        aviso('Agente iniciado.');
      };
      btnExec.addEventListener('click', dispararCodigo);
      inpTarefa.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); dispararCodigo(); } });

      // --- 3. Modos de Ambiente (Trabalho / Estudos / Testes QA) ---
      const ambBar = el('div', 'viagem-acoes');
      for (const p of (dados.ambientes || [])) {
        const b = el('button', p.testes ? 'botao forte' : 'botao', p.nome.replace('Ambiente de ', ''));
        b.type = 'button';
        b.title = p.descricao || '';
        b.addEventListener('click', async () => {
          b.disabled = true;
          mostrarSaida(p.nome, 'Preparando ambiente e rodando checagens Allowlist…');
          const r = await post('/dev', { acao: 'ambiente', perfil: p.id, projeto: inpProj.value.trim() });
          b.disabled = false;
          if (!r.ok) { mostrarSaida(p.nome, r.erro || 'Falhou.', true); return; }
          mostrarSaida(r.titulo || p.nome, r.resumo || 'Pronto.');
          aviso('Ambiente pronto.');
        });
        ambBar.append(b);
      }

      // --- 4. Suíte QA & Benchmark ---
      const qaBar = el('div', 'viagem-acoes');
      const btnQa = el('button', 'botao forte', 'Rodar Benchmark QA (Latência + Fallback + Gates)');
      btnQa.type = 'button';
      const notaQa = el('p', 'nota', dados.ultimo_qa?.arquivo ? `Último relatório salvo: ${dados.ultimo_qa.arquivo}` : 'Gera relatório completo em cerebro/arquivos/.');
      btnQa.addEventListener('click', async () => {
        btnQa.disabled = true;
        mostrarSaida('Auditoria QA', 'Medindo Ollama local, 8 cenários de fallback e 16 gates da Allowlist…');
        const r = await post('/dev', { acao: 'qa' });
        btnQa.disabled = false;
        if (!r.ok) { mostrarSaida('Auditoria QA', r.erro || 'Falhou.', true); return; }
        mostrarSaida(r.titulo || 'QA Concluído', r.resumo || 'Feito.');
        if (r.arquivo) notaQa.textContent = `Último relatório salvo: ${r.arquivo}`;
        aviso('Auditoria QA concluída.');
      });
      qaBar.append(btnQa);

      wrap.append(
        el('h3', '', 'Agentes de código no PC'),
        listaAg,
        el('h3', '', 'Codar ou criar site agora'),
        selAg,
        inpProj,
        inpTarefa,
        btnExec,
        el('h3', '', 'Modos de Ambiente (Allowlist-first)'),
        ambBar,
        el('h3', '', 'Suíte QA & Benchmark'),
        qaBar,
        notaQa,
        saida,
      );
      corpo.replaceChildren(wrap);
    },
  };
})();
