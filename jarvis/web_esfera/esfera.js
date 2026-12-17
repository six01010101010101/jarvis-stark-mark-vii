/* Esfera de partículas do Jarvis (v1.7.0). Só a esfera: milhares de pontos numa superfície viva que
   ondula com um "ruído" suave, gira devagar e reage ao estado.
   Espera: respira. Ouvindo: a superfície ondula com a sua voz. Pensando: gira e torce mais rápido.
   Respondendo: pulsa com a fala. Pontos somam luz (brilho) e mudam de tom com a profundidade. */
(() => {
  const reduzido = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const TAU = Math.PI * 2;
  const FAIXAS = 14;
  // por estado: energia da superfície, velocidade de giro, torção
  const ESTADOS = {
    espera: { energia: 0.10, giro: 0.15, torcao: 0.0 },
    ouvindo: { energia: 0.30, giro: 0.15, torcao: 0.0 },
    pensando: { energia: 0.42, giro: 0.84, torcao: 0.6 },
    falando: { energia: 0.38, giro: 0.36, torcao: 0.0 },
    offline: { energia: 0.03, giro: 0.03, torcao: 0.0 },
  };

  const hex = (c) => {
    const m = /^#?([0-9a-f]{6})$/i.exec(c || '');
    if (!m) return [224, 22, 43];
    const n = parseInt(m[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const mistura = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
  const tonsDe = (c) => ({ cor: c, frente: mistura(c, [255, 244, 242], 0.58), meio: mistura(c, [255, 230, 228], 0.18), fundo: mistura(c, [40, 6, 10], 0.3) });
  const rgba = ([r, g, b], a) => `rgba(${r},${g},${b},${a.toFixed(3)})`;

  let cv = null, ctx = null, w = 0, h = 0, dpr = 1, pontos = [];
  let estado = 'espera', nivelAlvo = 0, nivel = 0, energia = 0.1, giro = 0.1, torcao = 0, rot = 0;
  let quantidade = 3400, tons = tonsDe([224, 22, 43]), mouseX = 0, mouseY = 0, incX = 0, incY = 0;
  let ultimo = performance.now();
  const t0 = performance.now();
  const baldes = { frente: [], meio: [], fundo: [] };
  for (const g of Object.keys(baldes)) baldes[g] = Array.from({ length: FAIXAS }, () => []);

  function gerar() {
    const n = reduzido ? Math.min(quantidade, 1400) : quantidade;
    const ouro = Math.PI * (3 - Math.sqrt(5));
    const nCasca = Math.floor(n * 0.86), solto = 1.6 / Math.sqrt(nCasca);
    pontos = new Array(n);
    for (let i = 0; i < nCasca; i++) {      // casca: espiral de Fibonacci com cada ponto levemente solto (sem cara de grade)
      const y0 = 1 - 2 * ((i + 0.5) / nCasca), r0 = Math.sqrt(1 - y0 * y0), a = i * ouro;
      let x = Math.cos(a) * r0 + (Math.random() - 0.5) * solto, y = y0 + (Math.random() - 0.5) * solto, z = Math.sin(a) * r0 + (Math.random() - 0.5) * solto;
      const m = Math.hypot(x, y, z) || 1, raio = 1 + (Math.random() - 0.5) * 0.035;
      pontos[i] = { x: x / m * raio, y: y / m * raio, z: z / m * raio, b: 0.55 + Math.random() * 0.45, s: 0.85 + Math.random() * 0.55, f: Math.random() * TAU };
    }
    for (let i = nCasca; i < n; i++) {      // miolo: poeira mais fraca por dentro, dá volume
      const u = Math.random() * 2 - 1, a = Math.random() * TAU, r0 = Math.sqrt(1 - u * u), raio = 0.35 + Math.random() * 0.55;
      pontos[i] = { x: Math.cos(a) * r0 * raio, y: u * raio, z: Math.sin(a) * r0 * raio, b: 0.18 + Math.random() * 0.25, s: 0.7 + Math.random() * 0.4, f: Math.random() * TAU };
    }
  }

  function medir() {
    dpr = Math.min(devicePixelRatio || 1, 2);
    w = cv.clientWidth; h = cv.clientHeight;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  // "ruído" 3D barato: três camadas de senos cruzados, deslizando no tempo
  function ruido(x, y, z, t) {
    return Math.sin(x * 2.1 + t * 0.9) * Math.sin(y * 2.4 - t * 0.7) * Math.sin(z * 2.2 + t * 0.6)
      + 0.55 * Math.sin(x * 4.3 - t * 1.4) * Math.sin(y * 3.9 + t * 1.1) * Math.sin(z * 4.6 - t * 1.2)
      + 0.25 * Math.sin(x * 8.1 + t * 2.3) * Math.sin(y * 7.7 - t * 2.1) * Math.sin(z * 8.4 + t * 1.9);
  }

  function quadro(agora) {
    const dt = Math.min(0.05, (agora - ultimo) / 1000); ultimo = agora;
    const t = (agora - t0) / 1000;
    const alvo = ESTADOS[estado] || ESTADOS.espera;
    const suave = Math.min(1, dt * 2.5);
    energia += (alvo.energia - energia) * suave;
    giro += (alvo.giro - giro) * suave;
    torcao += (alvo.torcao - torcao) * suave;
    if (estado === 'falando') nivelAlvo = 0.35 + 0.65 * Math.abs(Math.sin(t * 7.1) * Math.sin(t * 2.7 + 0.6));
    nivel += (nivelAlvo - nivel) * Math.min(1, dt * 10);
    if (estado !== 'falando') nivelAlvo *= Math.pow(0.04, dt);
    rot += giro * dt * (reduzido ? 0.4 : 1);
    incX += (mouseY * 0.3 - incX) * Math.min(1, dt * 1.5);
    incY += (mouseX * 0.4 - incY) * Math.min(1, dt * 1.5);

    ctx.globalCompositeOperation = 'source-over';
    ctx.clearRect(0, 0, w, h);
    const cx = w / 2, cy = h / 2;
    const R = Math.min(w, h) * 0.24 * (1 + nivel * 0.1);

    // brilho atrás da esfera
    const brilho = 0.1 + energia * 0.25 + nivel * 0.3;
    const g = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, R * 1.9);
    g.addColorStop(0, rgba(tons.cor, Math.min(0.45, brilho)));
    g.addColorStop(0.45, rgba(tons.cor, brilho * 0.25));
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);

    for (const k of Object.keys(baldes)) for (const b of baldes[k]) b.length = 0;
    // Onda que corre pela superfície, como no Jarvis do vídeo: sin(fase + 6t + 5y), na força do som.
    let nv = nivel;
    if (estado === 'pensando') nv = 0.16 + 0.1 * Math.sin(t * 3.4);
    else if (estado === 'espera' || estado === 'offline') nv = Math.max(nv, 0.04 + 0.02 * Math.sin(t * 1.2));
    const onda = nv * (estado === 'ouvindo' || estado === 'falando' ? 0.6 : 0.35) * 0.24;
    const amp = 0.015 + energia * 0.08 + nivel * 0.1;
    const vel = 0.6 + energia * 1.6 + nivel * 1.2;
    const tt = t * vel;
    const rx = 0.42 + incX, cosX = Math.cos(rx), sinX = Math.sin(rx);
    for (let i = 0; i < pontos.length; i++) {
      const p = pontos[i];
      // torção (pensando): cada latitude gira num ritmo
      const ang = rot + incY + torcao * p.y * Math.sin(t * 1.3) * 1.4;
      const ca = Math.cos(ang), sa = Math.sin(ang);
      const d = 1 + onda * Math.sin(p.f + 6 * t + 5 * p.y) + amp * ruido(p.x, p.y, p.z, tt) + 0.01 * Math.sin(t * 1.6);
      const x = p.x * d, y = p.y * d, z = p.z * d;
      const x1 = x * ca - z * sa, z1 = x * sa + z * ca;
      const y2 = y * cosX - z1 * sinX, z2 = y * sinX + z1 * cosX;
      const persp = 1.9 / (2.4 - z2 * 0.6);
      const prof = (z2 + 1.4) / 2.8;               // 0 = fundo, 1 = frente
      const alfa = Math.min(1, p.b * (0.1 + prof * 0.95) * (0.95 + energia * 0.6 + nivel * 0.5));
      const grupo = prof > 0.62 ? 'frente' : prof > 0.38 ? 'meio' : 'fundo';
      const tam = (0.7 + prof * 1.6) * p.s;
      baldes[grupo][Math.max(0, Math.min(FAIXAS - 1, (alfa * FAIXAS) | 0))].push(cx + x1 * R * persp, cy + y2 * R * persp, tam);
    }
    ctx.globalCompositeOperation = 'lighter';     // pontos somam luz: brilho natural onde se acumulam
    for (const grupo of ['fundo', 'meio', 'frente']) {
      const tom = tons[grupo];
      for (let f = 0; f < FAIXAS; f++) {
        const b = baldes[grupo][f];
        if (!b.length) continue;
        ctx.fillStyle = rgba(tom, (f + 0.5) / FAIXAS);
        for (let k = 0; k < b.length; k += 3) {
          const s = b[k + 2];
          ctx.fillRect(b[k] - s / 2, b[k + 1] - s / 2, s, s);
        }
      }
    }
    requestAnimationFrame(quadro);
  }

  window.Esfera = {
    iniciar(canvas) {
      cv = canvas; ctx = cv.getContext('2d', { alpha: true });
      gerar(); medir();
      addEventListener('resize', medir);
      addEventListener('mousemove', (e) => { mouseX = e.clientX / innerWidth - 0.5; mouseY = e.clientY / innerHeight - 0.5; });
      requestAnimationFrame(quadro);
    },
    definirEstado(e) { estado = e in ESTADOS ? e : 'espera'; },
    definirNivel(n) { if (estado !== 'falando') nivelAlvo = Math.max(nivelAlvo, Math.max(0, Math.min(1, +n || 0))); },
    aparencia({ cor, particulas } = {}) {
      if (cor) tons = tonsDe(hex(cor));
      const n = Math.max(1000, Math.min(4000, +particulas || quantidade));
      if (n !== quantidade) { quantidade = n; gerar(); }
    },
  };
})();
