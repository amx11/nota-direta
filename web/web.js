// Versão do navegador: a tela é a mesma do aplicativo; o núcleo roda num Web Worker.
"use strict";
(function () {
  // Em /app/ é a versão com conta (iPhone e computador): notas de verdade pelo serviço de emissão do site.
  // Em qualquer outro endereço é a demonstração, com governo simulado.
  const CONTA = location.pathname.startsWith("/app");
  // Dentro do aplicativo de iPhone o programa vem do próprio aplicativo (endereço notadireta://).
  const IOS = location.protocol === "notadireta:";
  const trabalhador = new Worker("trabalhador.js", { type: "module" });
  const pendentes = new Map();
  let sequencia = 0;
  let avisaPronto;
  const pronto = new Promise((resolve, reject) => { avisaPronto = { resolve, reject }; });

  const cortina = document.createElement("div");
  cortina.id = "carregando";
  cortina.style.cssText = "position:fixed;inset:0;z-index:50;background:#F4F6F5;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:32px;font-family:Roboto,'Segoe UI',system-ui,sans-serif;color:#16211F";
  cortina.innerHTML = "<strong style='font-size:20px;margin-bottom:8px'>Nota Direta</strong><span id='carregando-texto' style='color:#5C6B68'>" + (IOS ? "Abrindo o programa" : "Abrindo o programa no navegador") + "</span><span style='color:#5C6B68;font-size:14px;margin-top:16px;max-width:320px'>" + (IOS ? "A primeira abertura leva alguns segundos." : CONTA ? "Na primeira vez leva alguns segundos: o programa é baixado para rodar no seu aparelho." : "Na primeira vez leva alguns segundos: o programa inteiro é baixado para rodar aqui, sem servidor.") + "</span>";
  document.addEventListener("DOMContentLoaded", () => document.body.append(cortina));

  // No aplicativo de iPhone, o andamento e os erros da abertura vão para um arquivo do aplicativo.
  const diario = (texto) => { if (IOS) fetch("/__nativo/diario", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texto: String(texto).slice(0, 2500) }) }).catch(() => {}); };
  if (IOS) {
    diario("página aberta: " + navigator.userAgent);
    window.addEventListener("error", (e) => diario("erro na página: " + (e.message || e.type) + " " + (e.filename || "") + ":" + (e.lineno || "")));
    window.addEventListener("unhandledrejection", (e) => diario("promessa rejeitada: " + (e.reason && (e.reason.stack || e.reason.message) || e.reason)));
    trabalhador.addEventListener("messageerror", () => diario("mensagem ilegível do núcleo"));
  }
  trabalhador.onmessage = (evento) => {
    const m = evento.data;
    if (m.tipo === "andamento" || m.tipo === "pronto" || m.tipo === "falha") diario(m.tipo + ": " + (m.texto || ""));
    if (m.tipo === "andamento") { const t = document.getElementById("carregando-texto"); if (t) t.textContent = m.texto; }
    else if (m.tipo === "pronto") { cortina.remove(); avisaPronto.resolve(); }
    else if (m.tipo === "falha") { const t = document.getElementById("carregando-texto"); if (t) t.textContent = "Não foi possível abrir o programa neste navegador. " + m.texto; avisaPronto.reject(new Error(m.texto)); }
    else if (pendentes.has(m.id)) { const p = pendentes.get(m.id); pendentes.delete(m.id); p(m); }
  };
  trabalhador.onerror = (e) => {
    diario("erro no núcleo: " + (e.message || "falha ao carregar") + " " + (e.filename || "") + ":" + (e.lineno || ""));
    const t = document.getElementById("carregando-texto"); if (t) t.textContent = "Não foi possível abrir o programa. " + (e.message || "");
    avisaPronto.reject(new Error(e.message || "falha ao carregar"));
  };

  const dizNaCortina = (texto, elo) => {
    const t = document.getElementById("carregando-texto") || cortina.querySelector("#carregando-texto");
    if (!t) return;
    t.textContent = texto;
    if (elo) { const a = document.createElement("a"); a.href = elo[0]; a.textContent = elo[1]; a.style.cssText = "display:block;margin-top:16px;font-weight:700;color:#1F3FA6"; t.after(a); }
  };

  // Versão com conta: confere a sessão do site, escolhe a empresa e diz ao trabalhador onde ficam os dados dela.
  async function abrirConta() {
    for (const [nome, valor] of [["apple-mobile-web-app-capable", "yes"], ["mobile-web-app-capable", "yes"], ["apple-mobile-web-app-title", "Nota Direta"]]) {
      const m = document.createElement("meta"); m.name = nome; m.content = valor; document.head.append(m);
    }
    for (const [rel, href] of [["manifest", "/app/manifest.webmanifest"], ["apple-touch-icon", "/img/icone-180.png"]]) {
      const l = document.createElement("link"); l.rel = rel; l.href = href; document.head.append(l);
    }
    let r;
    try { r = await fetch("/api/conta/eu", { credentials: "same-origin", headers: { Accept: "application/json" } }); }
    catch (e) { dizNaCortina("Sem conexão com o site. Confira a internet e abra de novo."); throw e; }
    if (r.status === 401) { location.replace("/entrar/?volta=/app/"); return new Promise(() => {}); }
    if (!r.ok) { dizNaCortina("O site não respondeu como esperado. Tente de novo em instantes."); throw new Error("conta " + r.status); }
    const eu = await r.json();
    const ativas = eu.empresas.filter((e) => e.situacao === "ativa");
    if (!ativas.length) {
      dizNaCortina(eu.empresas.length ? "A sua empresa ainda não está liberada para emitir." : "Cadastre a sua empresa no painel para emitir por aqui.", ["/painel/", "Abrir o painel"]);
      return new Promise(() => {});
    }
    let escolha = "";
    try { escolha = localStorage.getItem("nd-empresa") || ""; } catch (e) { /* navegação privada: usa a primeira */ }
    const empresa = ativas.find((e) => e.cnpj === escolha) || ativas[0];
    window.ContaWeb = {
      cnpj: empresa.cnpj_formatado, nome: empresa.nome, usuario: eu.usuario.nome, empresas: ativas.length,
      // Código de ativação pedido ao site com a sessão de quem está logado: liga este navegador à empresa.
      async codigo() {
        const p = await fetch("/api/conta/empresas/" + empresa.cnpj + "/codigo", { method: "POST", credentials: "same-origin",
          headers: { Accept: "application/json", "Content-Type": "application/json", "X-ND-Pedido": "1" }, body: "{}" });
        const j = await p.json().catch(() => ({}));
        if (!p.ok || !j.codigo) throw new Error(j.texto || "O site não liberou a ligação desta empresa.");
        return j.codigo;
      },
    };
    return { modo: "conta", api: location.origin + "/api", pasta: "/contas/" + empresa.cnpj };
  }
  (IOS ? Promise.resolve({ modo: "ios", api: "", pasta: "/dados" }) : CONTA ? abrirConta() : Promise.resolve({ modo: "demonstracao" })).then(
    (cfg) => trabalhador.postMessage({ acao: "iniciar", ...cfg }),
    (e) => avisaPronto.reject(e));

  function pede(mensagem) {
    return pronto.then(() => new Promise((resolve) => { const id = String(++sequencia); pendentes.set(id, resolve); trabalhador.postMessage({ id, ...mensagem }); }));
  }

  // Verificação do aplicativo de iPhone por ele mesmo (pedida pela conferência automática): prova que o
  // núcleo responde, que a conexão sai pelo aparelho e que o cofre do aparelho guarda e devolve.
  async function autoteste() {
    const passos = [];
    let certo = true;
    const tenta = async (nome, f) => {
      try { const r = await f(); passos.push(nome + ": ok" + (r ? " (" + r + ")" : "")); }
      catch (e) { certo = false; passos.push(nome + ": FALHOU " + (e && e.message || e)); }
    };
    const chamar = (m, a) => window.PonteWeb.chamar(m, a).then((r) => { if (r.ok) return r.dado; throw new Error(r.erro + " " + (r.detalhe || "")); });
    const nativo = (caminho, dado) => fetch("/__nativo/" + caminho, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(dado) }).then((r) => r.json());
    await tenta("núcleo", async () => { const e = await chamar("estado"); return "versão " + e.versao + ", demonstração=" + e.demonstracao + ", navegador=" + e.navegador; });
    await tenta("verificação do programa", async () => {
      const r = await chamar("autoteste");
      const ruins = r.itens.filter((i) => i.ok === false).map((i) => i.item + ": " + i.detalhe);
      if (ruins.length) throw new Error(ruins.join("; "));
      return r.itens.length + " itens";
    });
    await tenta("cofre do aparelho", async () => {
      const segredo = btoa("certificado de teste " + Date.now());
      const guardado = await nativo("cofre/proteger", { dados: segredo });
      if (!guardado.dados || guardado.dados === segredo) throw new Error("não protegeu");
      const devolvido = await nativo("cofre/revelar", { dados: guardado.dados });
      if (devolvido.dados !== segredo) throw new Error("não devolveu o mesmo conteúdo");
    });
    await tenta("consulta de CNPJ pela conexão do aparelho", async () => {
      const r = await chamar("buscar_cnpj", { cnpj: "33000167000101" });
      if (!r || !r.nome) throw new Error("sem resposta");
      return r.regime + ", " + r.regime_motivo;
    });
    await tenta("tela", async () => { const h1 = document.querySelector("#pagina h1"); if (!h1) throw new Error("sem título"); return h1.textContent; });
    diario("AUTOTESTE: " + (certo ? "tudo certo" : "FALHOU") + " | " + passos.join(" | "));
  }
  if (IOS && /[?&]autoteste=1/.test(location.search)) pronto.then(() => setTimeout(autoteste, 1500), (e) => diario("AUTOTESTE: FALHOU | o programa não abriu: " + (e && e.message || e)));

  window.PonteWeb = {
    pronto,
    chamar(metodo, argumentos) {
      return pede({ acao: "chamar", metodo, argumentos: JSON.stringify(argumentos || {}) }).then((m) => JSON.parse(m.texto));
    },
    // Abre (ou baixa) um arquivo gerado pelo programa: PDF ou XML da nota.
    async abrir(caminho, tipo, nome) {
      const m = await pede({ acao: "arquivo", caminho });
      if (IOS) {   // no iPhone quem abre ou compartilha o arquivo é o aparelho
        let binario = "";
        for (let i = 0; i < m.dados.length; i += 32768) binario += String.fromCharCode.apply(null, m.dados.subarray(i, i + 32768));
        await fetch("/__nativo/arquivo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ nome, tipo, dados: btoa(binario) }) });
        return m.dados.length;
      }
      const endereco = URL.createObjectURL(new Blob([m.dados], { type: tipo }));
      const elo = document.createElement("a");
      elo.href = endereco; elo.target = "_blank"; elo.rel = "noopener";
      if (tipo !== "application/pdf") elo.download = nome;
      document.body.append(elo); elo.click(); elo.remove();
      setTimeout(() => URL.revokeObjectURL(endereco), 60000);
      return m.dados.length;
    },
  };
})();
