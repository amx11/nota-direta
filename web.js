// Versão do navegador: a tela é a mesma do aplicativo; o núcleo roda num Web Worker.
"use strict";
(function () {
  const trabalhador = new Worker("trabalhador.js?v=914d967f96", { type: "module" });
  const pendentes = new Map();
  let sequencia = 0;
  let avisaPronto;
  const pronto = new Promise((resolve, reject) => { avisaPronto = { resolve, reject }; });

  const cortina = document.createElement("div");
  cortina.id = "carregando";
  cortina.style.cssText = "position:fixed;inset:0;z-index:50;background:#F4F6F5;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:32px;font-family:Roboto,'Segoe UI',system-ui,sans-serif;color:#16211F";
  cortina.innerHTML = "<strong style='font-size:20px;margin-bottom:8px'>Nota Direta</strong><span id='carregando-texto' style='color:#5C6B68'>Abrindo o programa no navegador</span><span style='color:#5C6B68;font-size:14px;margin-top:16px;max-width:320px'>Na primeira vez leva alguns segundos: o programa inteiro é baixado para rodar aqui, sem servidor.</span>";
  document.addEventListener("DOMContentLoaded", () => document.body.append(cortina));

  trabalhador.onmessage = (evento) => {
    const m = evento.data;
    if (m.tipo === "andamento") { const t = document.getElementById("carregando-texto"); if (t) t.textContent = m.texto; }
    else if (m.tipo === "pronto") { cortina.remove(); avisaPronto.resolve(); }
    else if (m.tipo === "falha") { const t = document.getElementById("carregando-texto"); if (t) t.textContent = "Não foi possível abrir o programa neste navegador. " + m.texto; avisaPronto.reject(new Error(m.texto)); }
    else if (pendentes.has(m.id)) { const p = pendentes.get(m.id); pendentes.delete(m.id); p(m); }
  };
  trabalhador.onerror = (e) => avisaPronto.reject(new Error(e.message || "falha ao carregar"));

  function pede(mensagem) {
    return pronto.then(() => new Promise((resolve) => { const id = String(++sequencia); pendentes.set(id, resolve); trabalhador.postMessage({ id, ...mensagem }); }));
  }

  window.PonteWeb = {
    pronto,
    chamar(metodo, argumentos) {
      return pede({ acao: "chamar", metodo, argumentos: JSON.stringify(argumentos || {}) }).then((m) => JSON.parse(m.texto));
    },
    // Abre (ou baixa) um arquivo gerado pelo programa: PDF ou XML da nota.
    async abrir(caminho, tipo, nome) {
      const m = await pede({ acao: "arquivo", caminho });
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
