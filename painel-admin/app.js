// Jarvis — Painel Admin v2 (Supabase Auth + tabelas jarvis_*).
// Sem build: supabase-js v2 via CDN. Atualização por polling a cada 10s
// (simples e suficiente para uso pessoal; realtime fica como melhoria futura).
// Todo texto vindo do banco é inserido com textContent (nunca innerHTML).

(function () {
  "use strict";

  var config = window.JARVIS_CONFIG || {};
  var url = String(config.SUPABASE_URL || "").trim();
  var anonKey = String(config.SUPABASE_ANON_KEY || "").trim();
  var configurado =
    url.indexOf("COLE_AQUI") === -1 &&
    anonKey.indexOf("COLE_AQUI") === -1 &&
    /^https:\/\/.+/.test(url) &&
    anonKey.length > 20;

  function $(id) { return document.getElementById(id); }
  function mostrar(id, visivel) { $(id).hidden = !visivel; }

  // ------------------------------------------------------------------ tema
  // Tema claro/escuro do painel: vale na hora e fica guardado no navegador.
  // A preferência também é salva em jarvis_config.tema quando o usuário
  // salva as configurações (aba Interface).
  var TEMA_CHAVE = "jarvis-painel-tema";
  function aplicarTema(tema) {
    var claro = tema === "claro";
    document.documentElement.setAttribute("data-theme", claro ? "light" : "dark");
    try { window.localStorage.setItem(TEMA_CHAVE, claro ? "claro" : "escuro"); } catch (e) { /* sem storage */ }
    var btn = $("btn-tema");
    if (btn) btn.textContent = claro ? "🌙 Tema escuro" : "☀️ Tema claro";
    var selectTema = $("cfg-tema");
    if (selectTema) selectTema.value = claro ? "claro" : "escuro";
  }
  function aplicarCorDestaque(cor) {
    if (/^#[0-9a-fA-F]{6}$/.test(String(cor || ""))) {
      document.documentElement.style.setProperty("--ciano", cor);
    }
  }
  (function temaInicial() {
    var salvo = null;
    try { salvo = window.localStorage.getItem(TEMA_CHAVE); } catch (e) { /* sem storage */ }
    aplicarTema(salvo === "claro" ? "claro" : "escuro");
  })();
  $("btn-tema").addEventListener("click", function () {
    var atual = document.documentElement.getAttribute("data-theme") === "light" ? "claro" : "escuro";
    aplicarTema(atual === "claro" ? "escuro" : "claro");
  });

  // Navegação inferior (só no celular, só logado): rola até a seção.
  document.querySelectorAll("[data-rolar]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var alvo = $(botao.getAttribute("data-rolar"));
      if (alvo) alvo.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  if (!configurado || !window.supabase) {
    // config.js ainda com placeholders (ou CDN indisponível): tela de ajuda,
    // sem tentar logar e sem erros no console.
    mostrar("tela-setup", true);
    return;
  }

  var supabase = window.supabase.createClient(url, anonKey);
  var abaAtual = "eventos";
  var pollingId = null;
  var configCarregada = false;
  var ultimoStatus = null;
  var ultimosEventos = [];

  // ---------------------------------------------------------------- helpers
  function texto(id, valor) {
    $(id).textContent = valor === null || valor === undefined || valor === "" ? "—" : String(valor);
  }

  function formatarData(iso) {
    if (!iso) return "—";
    var data = new Date(iso);
    if (isNaN(data.getTime())) return String(iso);
    return data.toLocaleString("pt-BR");
  }

  function feedback(id, mensagem, ehErro) {
    var el = $(id);
    el.textContent = mensagem;
    el.className = ehErro ? "feedback erro-feedback" : "feedback";
    el.hidden = !mensagem;
  }

  function itemLista(meta, etiqueta, corpo, classeEtiqueta, resultado) {
    var li = document.createElement("li");
    if (meta) {
      var metaEl = document.createElement("span");
      metaEl.className = "meta";
      metaEl.textContent = meta;
      li.appendChild(metaEl);
    }
    if (etiqueta) {
      var tag = document.createElement("span");
      tag.className = "etiqueta" + (classeEtiqueta ? " " + classeEtiqueta : "");
      tag.textContent = etiqueta;
      li.appendChild(tag);
    }
    li.appendChild(document.createTextNode(corpo || ""));
    if (resultado) {
      var res = document.createElement("span");
      res.className = "resultado";
      res.textContent = resultado;
      li.appendChild(res);
    }
    return li;
  }

  function preencherLista(idLista, itens) {
    var lista = $(idLista);
    while (lista.firstChild) lista.removeChild(lista.firstChild);
    itens.forEach(function (item) { lista.appendChild(item); });
    return itens.length;
  }

  // ------------------------------------------------------------------ login
  $("form-login").addEventListener("submit", function (evento) {
    evento.preventDefault();
    var btn = $("btn-entrar");
    btn.disabled = true;
    feedback("login-erro", "");
    supabase.auth
      .signInWithPassword({
        email: $("login-email").value.trim(),
        password: $("login-senha").value,
      })
      .then(function (resposta) {
        if (resposta.error) {
          feedback("login-erro", "Não consegui entrar: " + resposta.error.message, true);
        }
      })
      .finally(function () { btn.disabled = false; });
  });

  // ------------------------------------------------- login social (OAuth)
  // Cada provedor precisa estar ATIVADO em Supabase → Authentication →
  // Providers (o pai está ativando Google e GitHub). Se o provedor ainda
  // não estiver ativado, o Supabase responde 400 validation_failed /
  // "Unsupported provider": em vez de travar ou mostrar tela em branco,
  // avisamos em pt-BR e deixamos o botão cinza/desativado. E-mail continua
  // funcionando normalmente.
  var NOMES_PROVEDOR = { google: "Google", github: "GitHub" };
  function desabilitarProvedor(provedor, motivo) {
    var btn = $("btn-" + provedor);
    if (!btn) return;
    btn.disabled = true;
    btn.classList.add("btn-oauth-desativado");
    btn.title = motivo;
  }
  function erroProvedorNaoAtivado(erro) {
    if (!erro) return false;
    var msg = String((erro.message || "") + " " + (erro.error_description || "")).toLowerCase();
    return (
      erro.code === "validation_failed" ||
      erro.status === 400 ||
      msg.indexOf("unsupported provider") !== -1 ||
      msg.indexOf("provider is not enabled") !== -1
    );
  }
  function loginOAuth(provedor) {
    var btn = $("btn-" + provedor);
    feedback("login-erro", "");
    supabase.auth
      .signInWithOAuth({
        provider: provedor,
        options: { redirectTo: window.location.origin + window.location.pathname },
      })
      .then(function (resposta) {
        if (!resposta.error) return;
        if (erroProvedorNaoAtivado(resposta.error)) {
          var nome = NOMES_PROVEDOR[provedor] || provedor;
          desabilitarProvedor(
            provedor,
            "Login com " + nome + " ainda não está ativado no Supabase."
          );
          feedback(
            "login-erro",
            "Login com " + nome + " ainda não está ativado no Supabase — use e-mail" +
              (provedor === "google" ? " ou GitHub" : " ou Google") + ".",
            true
          );
        } else {
          feedback("login-erro", "Login com " + (NOMES_PROVEDOR[provedor] || provedor) + " indisponível: " + resposta.error.message, true);
        }
      })
      .catch(function (erro) {
        feedback("login-erro", "Login com " + (NOMES_PROVEDOR[provedor] || provedor) + " indisponível: " + (erro && erro.message ? erro.message : erro), true);
      });
  }
  $("btn-google").addEventListener("click", function () { loginOAuth("google"); });
  $("btn-github").addEventListener("click", function () { loginOAuth("github"); });

  // Erro de callback do OAuth: o Supabase devolve o usuário para cá com
  // ?error=... (ou #error=...) em vez de uma sessão. Mostrar a mensagem
  // legível em vez de tela em branco, e desativar o provedor culpado.
  function tratarErroCallback() {
    var params = new window.URLSearchParams(window.location.search);
    var hash = new window.URLSearchParams((window.location.hash || "").replace(/^#/, ""));
    var erro = params.get("error") || hash.get("error");
    if (!erro) return;
    var descricao = params.get("error_description") || hash.get("error_description") || "";
    descricao = descricao.replace(/\+/g, " ");
    var texto = decodeURIComponent(descricao || erro);
    var provedor = /github/i.test(texto) ? "github" : /google/i.test(texto) ? "google" : null;
    if (erroProvedorNaoAtivado({ message: texto, code: erro === "validation_failed" ? "validation_failed" : "" })) {
      if (provedor) {
        var nome = NOMES_PROVEDOR[provedor];
        desabilitarProvedor(provedor, "Login com " + nome + " ainda não está ativado no Supabase.");
        feedback("login-erro", "Login com " + nome + " ainda não está ativado no Supabase — use e-mail ou o outro provedor.", true);
      } else {
        feedback("login-erro", "Login social indisponível: " + texto + " Use e-mail e senha.", true);
      }
    } else {
      feedback("login-erro", "Não consegui voltar do login social: " + texto + " Tente de novo ou use e-mail e senha.", true);
    }
    // Limpa os parâmetros de erro da URL para não repetir o aviso ao recarregar.
    try {
      window.history.replaceState(null, "", window.location.pathname);
    } catch (e) { /* sem history */ }
  }

  $("btn-cadastrar").addEventListener("click", function () {
    var email = $("login-email").value.trim();
    var senha = $("login-senha").value;
    if (!email || !senha) {
      feedback("login-erro", "Preencha e-mail e senha acima e clique de novo para criar a conta.", true);
      return;
    }
    var btn = $("btn-cadastrar");
    btn.disabled = true;
    feedback("login-erro", "");
    supabase.auth
      .signUp({ email: email, password: senha })
      .then(function (resposta) {
        if (resposta.error) {
          feedback("login-erro", "Não consegui criar a conta: " + resposta.error.message, true);
        } else if (resposta.data && resposta.data.session) {
          feedback("login-erro", "Conta criada! Entrando no painel…");
        } else {
          feedback("login-erro", "Conta criada! Confirme pelo link que chegou no seu e-mail e depois clique em Entrar.");
        }
      })
      .finally(function () { btn.disabled = false; });
  });

  $("btn-sair").addEventListener("click", function () {
    pararTesteMic();
    supabase.auth.signOut();
  });

  function aplicarSessao(sessao) {
    var logado = Boolean(sessao && sessao.user);
    mostrar("tela-login", !logado);
    mostrar("tela-painel", logado);
    mostrar("btn-sair", logado);
    mostrar("btn-atualizar", logado);
    var nav = $("nav-inferior");
    if (nav) nav.hidden = !logado;
    var emailEl = $("usuario-email");
    emailEl.hidden = !logado;
    emailEl.textContent = logado ? (sessao.user.email || "") : "";
    if (logado) {
      configCarregada = false;
      atualizarTudo();
      if (!pollingId) pollingId = window.setInterval(atualizarTudo, 10000);
    } else if (pollingId) {
      window.clearInterval(pollingId);
      pollingId = null;
    }
  }

  tratarErroCallback();
  supabase.auth.getSession().then(function (resposta) {
    aplicarSessao(resposta.data.session);
  });
  supabase.auth.onAuthStateChange(function (_evento, sessao) {
    // Erro de callback (ex.: provedor desativado) chega aqui sem sessão:
    // mostrar a mensagem em vez de ficar na tela de login em silêncio.
    if (!sessao) tratarErroCallback();
    aplicarSessao(sessao);
  });

  $("btn-atualizar").addEventListener("click", function () {
    var btn = $("btn-atualizar");
    btn.disabled = true;
    btn.textContent = "↻ Atualizando…";
    atualizarTudo();
    window.setTimeout(function () {
      btn.disabled = false;
      btn.textContent = "↻ Atualizar";
    }, 1200);
  });

  // ----------------------------------------------------------------- status
  function atualizarStatus() {
    return supabase
      .from("jarvis_status")
      .select("*")
      .eq("id", 1)
      .maybeSingle()
      .then(function (resposta) {
        var badge = $("status-badge");
        var status = resposta.data;
        if (resposta.error || !status) {
          badge.textContent = "sem sinal";
          badge.className = "badge badge-offline";
          ultimoStatus = null;
          return;
        }
        ultimoStatus = status;
        var atualizado = status.atualizado_em ? new Date(status.atualizado_em).getTime() : 0;
        var online = status.online !== false && Date.now() - atualizado < 45000;
        badge.textContent = online ? "online" : "offline";
        badge.className = "badge " + (online ? "badge-online" : "badge-offline");
        texto("st-versao", status.versao);
        texto("dev-versao", status.versao ? "v" + status.versao : null);
        texto("st-microfone", status.microfone_nome);
        texto("st-sinal", status.microfone_sinal);
        texto("st-plano", status.plano_gemini);
        texto("st-iniciado", formatarData(status.iniciado_em));
        texto("st-atualizado", formatarData(status.atualizado_em));
        texto("st-comando", status.ultimo_comando);
        texto("st-resposta", status.ultima_resposta);
        mostrar("st-erro-linha", Boolean(status.ultimo_erro));
        texto("st-erro", status.ultimo_erro);
      });
  }

  // ----------------------------------------------------------------- config
  // Campos genéricos: cada input/select da aba de configurações tem
  // data-cfg="coluna_da_tabela_jarvis_config". Carregar e salvar passam por
  // aqui, então uma coluna nova no schema só precisa do campo no HTML.
  function camposConfig() {
    return Array.prototype.slice.call(
      document.querySelectorAll("#form-config [data-cfg]")
    );
  }
  function valorCampo(campo) {
    if (campo.type === "checkbox") return campo.checked;
    if (campo.type === "range" || campo.type === "number") return Number(campo.value);
    return campo.value;
  }
  function definirCampo(campo, valor) {
    if (valor === null || valor === undefined) return; // mantém o padrão do HTML
    if (campo.type === "checkbox") {
      campo.checked = valor !== false;
    } else if (campo.type === "range" || campo.type === "number") {
      campo.value = valor;
    } else {
      campo.value = String(valor);
    }
    campo.dispatchEvent(new window.Event("input", { bubbles: true }));
    campo.dispatchEvent(new window.Event("change", { bubbles: true }));
  }

  function atualizarConfig() {
    if (configCarregada) return Promise.resolve(); // não sobrescrever edição
    return supabase
      .from("jarvis_config")
      .select("*")
      .eq("id", 1)
      .maybeSingle()
      .then(function (resposta) {
        if (resposta.error || !resposta.data) return;
        var cfg = resposta.data;
        camposConfig().forEach(function (campo) {
          definirCampo(campo, cfg[campo.getAttribute("data-cfg")]);
        });
        if (cfg.tema) aplicarTema(cfg.tema);
        if (cfg.cor_destaque) aplicarCorDestaque(cfg.cor_destaque);
        configCarregada = true;
      });
  }

  // Rótulos ao vivo dos sliders + prévia imediata de tema/cor.
  function rotuloRange(idCampo, idRotulo, formato) {
    var campo = $(idCampo);
    if (!campo) return;
    campo.addEventListener("input", function (evento) {
      $(idRotulo).textContent = formato(Number(evento.target.value));
    });
  }
  rotuloRange("cfg-sensibilidade", "cfg-sensibilidade-valor", function (v) { return v.toFixed(1); });
  rotuloRange("cfg-voz-velocidade", "cfg-voz-velocidade-valor", function (v) { return String(Math.round(v)); });
  rotuloRange("cfg-voz-volume", "cfg-voz-volume-valor", function (v) { return Math.round(v * 100) + "%"; });
  $("cfg-tema").addEventListener("change", function (evento) { aplicarTema(evento.target.value); });
  $("cfg-cor-destaque").addEventListener("input", function (evento) { aplicarCorDestaque(evento.target.value); });

  // Abas das seções de configurações.
  function definirSecaoConfig(nome) {
    document.querySelectorAll(".aba-config").forEach(function (botao) {
      botao.classList.toggle("ativa", botao.getAttribute("data-secao-config") === nome);
    });
    document.querySelectorAll(".secao-config").forEach(function (secao) {
      secao.hidden = secao.id !== "secao-config-" + nome;
    });
  }
  document.querySelectorAll(".aba-config").forEach(function (botao) {
    botao.addEventListener("click", function () {
      definirSecaoConfig(botao.getAttribute("data-secao-config"));
    });
  });

  $("form-config").addEventListener("submit", function (evento) {
    evento.preventDefault();
    var palavra = String($("cfg-palavra").value || "").trim().toLowerCase();
    if (palavra && !/^[a-z0-9]{2,20}$/.test(palavra)) {
      feedback("config-feedback", "Palavra de ativação: use 2 a 20 letras/números, sem espaços nem acentos.", true);
      return;
    }
    var carga = { id: 1, atualizado_em: new Date().toISOString() };
    camposConfig().forEach(function (campo) {
      var chave = campo.getAttribute("data-cfg");
      var valor = valorCampo(campo);
      if (typeof valor === "string") valor = valor.trim();
      if (chave === "palavra_ativacao") valor = palavra || "jarvis";
      if (chave === "microfone_nome" && typeof valor === "string") valor = valor.slice(0, 120);
      if (chave === "nome_usuario" && typeof valor === "string") valor = valor.slice(0, 80);
      if (chave === "sensibilidade") valor = Math.max(1, Math.min(6, Number(valor) || 3));
      if (chave === "voz_velocidade") valor = Math.max(120, Math.min(240, Math.round(Number(valor) || 175)));
      if (chave === "voz_volume") valor = Math.max(0, Math.min(1, Number(valor) || 0));
      carga[chave] = valor;
    });
    var btn = evento.target.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    feedback("config-feedback", "Salvando…");
    supabase
      .from("jarvis_config")
      .upsert(carga)
      .then(function (resposta) {
        if (resposta.error) {
          feedback("config-feedback", "Erro ao salvar: " + resposta.error.message, true);
        } else {
          feedback("config-feedback", "Salvo ✓ — o Jarvis aplica cada ajuste no tempo indicado na aba (na hora ou no próximo reinício).");
        }
      })
      .finally(function () { if (btn) btn.disabled = false; });
  });

  // ------------------------------------------- teste de microfone (painel)
  // Usa o microfone DESTE aparelho/navegador (não o do PC do Jarvis):
  // getUserMedia + Web Audio AnalyserNode, barra ao vivo que sobe ao falar.
  var micStream = null;
  var micAudioCtx = null;
  var micAnalyser = null;
  var micRafId = null;
  var micPico = 0;

  function pararTesteMic() {
    if (micRafId !== null) {
      window.cancelAnimationFrame(micRafId);
      micRafId = null;
    }
    if (micStream) {
      micStream.getTracks().forEach(function (trilha) { trilha.stop(); });
      micStream = null;
    }
    if (micAudioCtx) {
      var ctx = micAudioCtx;
      micAudioCtx = null;
      if (ctx.close) ctx.close().catch(function () { /* já fechado */ });
    }
    micAnalyser = null;
    micPico = 0;
    var barra = $("mic-barra");
    if (barra) barra.style.width = "0%";
    var pico = $("mic-pico");
    if (pico) pico.textContent = "0%";
    var veredito = $("mic-veredito");
    if (veredito) veredito.textContent = "Microfone parado.";
    mostrar("btn-mic-iniciar", true);
    mostrar("btn-mic-parar", false);
  }

  function loopMic() {
    if (!micAnalyser) return;
    var dados = new Uint8Array(micAnalyser.fftSize);
    micAnalyser.getByteTimeDomainData(dados);
    var soma = 0;
    for (var i = 0; i < dados.length; i++) {
      var v = (dados[i] - 128) / 128;
      soma += v * v;
    }
    var rms = Math.sqrt(soma / dados.length);
    var nivel = Math.min(100, Math.round(rms * 600));
    if (nivel > micPico) micPico = nivel;
    $("mic-barra").style.width = nivel + "%";
    $("mic-pico").textContent = micPico + "%";
    var veredito;
    if (nivel < 3) veredito = "Sem sinal — fale perto do microfone.";
    else if (nivel < 15) veredito = "Sinal fraco — chegue mais perto ou aumente o volume do microfone.";
    else veredito = "Captando sua voz ✓ — o microfone está funcionando.";
    $("mic-veredito").textContent = veredito;
    micRafId = window.requestAnimationFrame(loopMic);
  }

  $("btn-mic-iniciar").addEventListener("click", function () {
    feedback("mic-erro", "");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      feedback("mic-erro", "Este navegador não permite testar o microfone. Tente no Chrome ou Edge.", true);
      return;
    }
    $("btn-mic-iniciar").disabled = true;
    navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then(function (stream) {
        micStream = stream;
        var AudioCtx = window.AudioContext || window.webkitAudioContext;
        micAudioCtx = new AudioCtx();
        var fonte = micAudioCtx.createMediaStreamSource(stream);
        micAnalyser = micAudioCtx.createAnalyser();
        micAnalyser.fftSize = 2048;
        fonte.connect(micAnalyser);
        micPico = 0;
        mostrar("btn-mic-iniciar", false);
        mostrar("btn-mic-parar", true);
        $("btn-mic-iniciar").disabled = false;
        $("mic-veredito").textContent = "Ouvindo… fale alguma coisa.";
        micRafId = window.requestAnimationFrame(loopMic);
      })
      .catch(function (erro) {
        $("btn-mic-iniciar").disabled = false;
        if (erro && erro.name === "NotAllowedError") {
          feedback("mic-erro", "Permita o microfone no navegador para testar (ícone de cadeado na barra de endereço → Microfone → Permitir).", true);
        } else if (erro && erro.name === "NotFoundError") {
          feedback("mic-erro", "Nenhum microfone encontrado neste aparelho.", true);
        } else {
          feedback("mic-erro", "Não consegui abrir o microfone: " + (erro && erro.message ? erro.message : erro), true);
        }
      });
  });
  $("btn-mic-parar").addEventListener("click", pararTesteMic);
  window.addEventListener("pagehide", pararTesteMic);

  // --------------------------------------------------------------- comandos
  function enviarComando(comando) {
    var limpo = String(comando || "").trim();
    if (!limpo) return;
    supabase
      .from("jarvis_comandos")
      .insert({ comando: limpo.slice(0, 500), status: "pendente" })
      .then(function (resposta) {
        if (resposta.error) {
          feedback("comando-feedback", "Erro ao enviar: " + resposta.error.message, true);
        } else {
          feedback("comando-feedback", "Comando enviado: " + limpo);
          atualizarComandos();
        }
      });
  }

  document.querySelectorAll("[data-comando]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      enviarComando(botao.getAttribute("data-comando"));
    });
  });

  $("form-comando").addEventListener("submit", function (evento) {
    evento.preventDefault();
    enviarComando($("comando-texto").value);
    $("comando-texto").value = "";
  });

  // Frase de teste: o Jarvis no PC responde em voz alta (se ligado) e o
  // resultado aparece em "Últimos comandos". Usa o caminho normal de
  // comando do assistente, sem comando novo no PC.
  $("btn-frase-teste").addEventListener("click", function () {
    enviarComando("Jarvis, esta é uma frase de teste enviada do painel. Responda com uma frase curta dizendo que me ouviu.");
  });

  $("btn-verificar-agora").addEventListener("click", function () {
    enviarComando("verificar_atualizacao");
  });

  function atualizarComandos() {
    return supabase
      .from("jarvis_comandos")
      .select("id, comando, status, resultado, criado_em, executado_em")
      .order("criado_em", { ascending: false })
      .limit(15)
      .then(function (resposta) {
        if (resposta.error) return;
        var itens = (resposta.data || []).map(function (cmd) {
          return itemLista(
            formatarData(cmd.criado_em),
            cmd.status || "pendente",
            cmd.comando || "",
            cmd.status || "pendente",
            cmd.resultado ? "Resultado: " + cmd.resultado : ""
          );
        });
        if (!itens.length) {
          itens = [itemLista("", "", "Nenhum comando enviado ainda.")];
        }
        preencherLista("lista-comandos", itens);
      });
  }

  // -------------------------------------------------------------- atividade
  function definirAba(aba) {
    abaAtual = aba;
    ["eventos", "conversas", "memorias"].forEach(function (nome) {
      $("aba-" + nome).className = "aba" + (nome === aba ? " ativa" : "");
    });
    atualizarAtividade();
  }
  $("aba-eventos").addEventListener("click", function () { definirAba("eventos"); });
  $("aba-conversas").addEventListener("click", function () { definirAba("conversas"); });
  $("aba-memorias").addEventListener("click", function () { definirAba("memorias"); });

  function atualizarAtividade() {
    var consulta;
    if (abaAtual === "eventos") {
      consulta = supabase
        .from("jarvis_eventos")
        .select("tipo, texto, criado_em")
        .order("criado_em", { ascending: false })
        .limit(50)
        .then(function (resposta) {
          ultimosEventos = resposta.data || [];
          return ultimosEventos.map(function (ev) {
            return itemLista(formatarData(ev.criado_em), ev.tipo || "info", ev.texto || "(sem texto)");
          });
        });
    } else if (abaAtual === "conversas") {
      consulta = supabase
        .from("jarvis_conversations")
        .select("role, content, criado_em")
        .order("criado_em", { ascending: false })
        .limit(50)
        .then(function (resposta) {
          return (resposta.data || []).map(function (msg) {
            var quem = msg.role === "assistant" ? "Jarvis" : msg.role === "user" ? "Você" : msg.role;
            return itemLista(formatarData(msg.criado_em), quem || "?", msg.content || "");
          });
        });
    } else {
      consulta = supabase
        .from("jarvis_memories")
        .select("key, value, category, criado_em")
        .order("criado_em", { ascending: false })
        .limit(100)
        .then(function (resposta) {
          return (resposta.data || []).map(function (mem) {
            return itemLista(
              (mem.category || "geral") + " · " + formatarData(mem.criado_em),
              mem.key || "?",
              mem.value || ""
            );
          });
        });
    }
    return consulta.then(function (itens) {
      var total = preencherLista("lista-atividade", itens);
      mostrar("atividade-vazia", total === 0);
    }).catch(function () {
      mostrar("atividade-vazia", true);
    });
  }

  // ------------------------------------------------------------ desenvolvedor
  function atualizarLogs() {
    return supabase
      .from("jarvis_eventos")
      .select("tipo, texto, criado_em")
      .in("tipo", ["erro", "config", "microfone"])
      .order("criado_em", { ascending: false })
      .limit(20)
      .then(function (resposta) {
        if (resposta.error) return;
        var itens = (resposta.data || []).map(function (ev) {
          return itemLista(formatarData(ev.criado_em), ev.tipo || "info", ev.texto || "(sem texto)");
        });
        var total = preencherLista("lista-logs", itens);
        mostrar("logs-vazios", total === 0);
      });
  }

  // Diagnóstico do painel (não do PC): status + config + últimos eventos,
  // para colar na conversa com o Dog. O diagnóstico completo do PC continua
  // sendo o botão "Copiar diagnóstico" dentro do Jarvis.
  $("btn-copiar-diagnostico").addEventListener("click", function () {
    var linhas = [
      "Jarvis — diagnóstico do painel (" + new Date().toLocaleString("pt-BR") + ")",
      "Painel: " + window.location.href,
      "Navegador: " + (navigator.userAgent || "?"),
      "--- status ---",
      ultimoStatus ? JSON.stringify(ultimoStatus, null, 2) : "(sem status — Jarvis offline ou sem monitoramento)",
      "--- últimos eventos ---",
    ];
    if (ultimosEventos.length) {
      ultimosEventos.slice(0, 10).forEach(function (ev) {
        linhas.push((ev.criado_em || "") + " [" + (ev.tipo || "info") + "] " + (ev.texto || ""));
      });
    } else {
      linhas.push("(nenhum evento carregado)");
    }
    var textoDiag = linhas.join("\n");
    function copiado() {
      feedback("config-feedback", "Diagnóstico do painel copiado ✓ — cole na conversa com o Dog.");
      definirSecaoConfig("desenvolvedor");
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(textoDiag).then(copiado, function () {
        feedback("config-feedback", "Não consegui copiar automaticamente. Selecione o texto do diagnóstico manualmente.", true);
      });
    } else {
      var area = document.createElement("textarea");
      area.value = textoDiag;
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        copiado();
      } catch (e) {
        feedback("config-feedback", "Não consegui copiar automaticamente neste navegador.", true);
      }
      document.body.removeChild(area);
    }
  });

  function atualizarTudo() {
    atualizarStatus();
    atualizarConfig();
    atualizarComandos();
    atualizarAtividade();
    atualizarLogs();
  }
})();
