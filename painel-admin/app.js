// Jarvis — Painel Admin (Supabase Auth + tabelas jarvis_*).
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

  $("btn-google").addEventListener("click", function () {
    supabase.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin + window.location.pathname },
    }).then(function (resposta) {
      if (resposta.error) {
        feedback("login-erro", "Login com Google indisponível: " + resposta.error.message, true);
      }
    });
  });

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
    supabase.auth.signOut();
  });

  function aplicarSessao(sessao) {
    var logado = Boolean(sessao && sessao.user);
    mostrar("tela-login", !logado);
    mostrar("tela-painel", logado);
    mostrar("btn-sair", logado);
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

  supabase.auth.getSession().then(function (resposta) {
    aplicarSessao(resposta.data.session);
  });
  supabase.auth.onAuthStateChange(function (_evento, sessao) {
    aplicarSessao(sessao);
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
          return;
        }
        var atualizado = status.atualizado_em ? new Date(status.atualizado_em).getTime() : 0;
        var online = status.online !== false && Date.now() - atualizado < 45000;
        badge.textContent = online ? "online" : "offline";
        badge.className = "badge " + (online ? "badge-online" : "badge-offline");
        texto("st-versao", status.versao);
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
        if (cfg.sensibilidade !== null && cfg.sensibilidade !== undefined) {
          $("cfg-sensibilidade").value = cfg.sensibilidade;
          $("cfg-sensibilidade-valor").textContent = Number(cfg.sensibilidade).toFixed(1);
        }
        $("cfg-microfone").value = cfg.microfone_nome || "";
        $("cfg-modo-amigo").checked = cfg.modo_amigo !== false;
        $("cfg-palavra").value = cfg.palavra_ativacao || "jarvis";
        configCarregada = true;
      });
  }

  $("cfg-sensibilidade").addEventListener("input", function (evento) {
    $("cfg-sensibilidade-valor").textContent = Number(evento.target.value).toFixed(1);
  });

  $("form-config").addEventListener("submit", function (evento) {
    evento.preventDefault();
    var palavra = $("cfg-palavra").value.trim().toLowerCase();
    if (palavra && !/^[a-z0-9]{2,20}$/.test(palavra)) {
      feedback("config-feedback", "Palavra de ativação: use 2 a 20 letras/números, sem espaços nem acentos.", true);
      return;
    }
    supabase
      .from("jarvis_config")
      .upsert({
        id: 1,
        sensibilidade: Number($("cfg-sensibilidade").value),
        microfone_nome: $("cfg-microfone").value.trim().slice(0, 120),
        modo_amigo: $("cfg-modo-amigo").checked,
        palavra_ativacao: palavra || "jarvis",
        atualizado_em: new Date().toISOString(),
      })
      .then(function (resposta) {
        if (resposta.error) {
          feedback("config-feedback", "Erro ao salvar: " + resposta.error.message, true);
        } else {
          feedback("config-feedback", "Salvo! O Jarvis aplica em até ~15 segundos.");
        }
      });
  });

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
          return (resposta.data || []).map(function (ev) {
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

  function atualizarTudo() {
    atualizarStatus();
    atualizarConfig();
    atualizarComandos();
    atualizarAtividade();
  }
})();
