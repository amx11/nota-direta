/* Nota Direta: tela do aplicativo. Toda regra fiscal fica no núcleo (ponte.py);
   aqui só se desenha a tela e se conversa com a ponte. */
"use strict";

// Itens vazios (null, undefined, false) numa lista de filhos são ignorados. Sem isto o
// navegador escreve a palavra "null" na tela (defeito visto no quadro Resumo, versão 0.1.0).
const trocaFilhosOriginal = Element.prototype.replaceChildren;
Element.prototype.replaceChildren = function (...filhos) {
  return trocaFilhosOriginal.apply(this, filhos.flat().filter((f) => f !== null && f !== undefined && f !== false));
};

// --- conversa com o núcleo ---------------------------------------------------------
const pendentes = new Map();
let sequencia = 0;
const noAparelho = typeof window.Nativo !== "undefined";

window.__resposta = (id, texto) => {
  const p = pendentes.get(id);
  if (!p) return;
  pendentes.delete(id);
  let r;
  try { r = JSON.parse(texto); } catch (e) { r = { ok: false, erro: "Resposta ilegível do aplicativo." }; }
  if (r.ok) p.resolve(r.dado); else { const erro = new Error(r.erro); erro.detalhe = r.detalhe || ""; p.reject(erro); }
};

function api(metodo, argumentos = {}) {
  if (noAparelho) {
    return new Promise((resolve, reject) => {
      const id = String(++sequencia);
      pendentes.set(id, { resolve, reject });
      window.Nativo.chamar(id, metodo, JSON.stringify(argumentos));
    });
  }
  if (window.PonteWeb) {  // versão do navegador: o núcleo roda num Web Worker (web/web.js)
    return window.PonteWeb.chamar(metodo, argumentos).then((r) => { if (r.ok) return r.dado; const erro = new Error(r.erro); erro.detalhe = r.detalhe || ""; throw erro; });
  }
  // No computador (conferência da tela): a mesma ponte atrás de um servidor local.
  return fetch("/api/" + metodo, { method: "POST", body: JSON.stringify(argumentos) })
    .then((r) => r.json())
    .then((r) => { if (r.ok) return r.dado; const erro = new Error(r.erro); erro.detalhe = r.detalhe || ""; throw erro; });
}

function escolherArquivo() {
  if (noAparelho) {
    return new Promise((resolve, reject) => {
      const id = String(++sequencia);
      pendentes.set(id, { resolve, reject });
      window.Nativo.escolherArquivo(id);
    });
  }
  return new Promise((resolve) => {
    const entrada = h("input", { type: "file", accept: ".pfx,.p12" });
    entrada.onchange = () => {
      const arq = entrada.files[0];
      if (!arq) return resolve(null);
      const leitor = new FileReader();
      leitor.onload = () => resolve({ nome: arq.name, b64: String(leitor.result).split(",")[1] });
      leitor.readAsDataURL(arq);
    };
    entrada.click();
  });
}

function nativo(acao, ...args) {
  if (noAparelho) return window.Nativo[acao](...args);
  if (acao === "copiar") return navigator.clipboard && navigator.clipboard.writeText(args[0]);
  if (window.PonteWeb && (acao === "compartilhar" || acao === "abrir")) return window.PonteWeb.abrir(args[0], args[1], args[2]);
  if (acao === "compartilhar" || acao === "abrir") window.open("/arquivo?caminho=" + encodeURIComponent(args[0]), "_blank");
}

// --- utilidades de tela ---------------------------------------------------------------
function h(tag, props, ...filhos) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked" || k === "disabled" || k === "hidden") el[k] = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const f of filhos.flat()) if (f !== null && f !== undefined && f !== false) el.append(f.nodeType ? f : document.createTextNode(String(f)));
  return el;
}
const $ = (sel) => document.querySelector(sel);
const campo = (rotulo, entrada) => h("label", { class: "campo" }, h("span", {}, rotulo), entrada);
const aviso = (tipo, texto) => (texto ? h("div", { class: "aviso " + tipo, role: tipo === "erro" ? "alert" : "status" }, texto) : null);
// Endereço de fora (portal da Receita): no aparelho abre no navegador do sistema; na web, em outra aba.
const abrirLink = (url) => { if (noAparelho) window.location.href = url; else window.open(url, "_blank", "noopener"); };
const passo = (n, texto) => h("h2", { class: "passo" }, h("span", { class: "num" }, String(n)), texto);
const botao = (texto, aoClicar, classe = "") => h("button", { type: "button", class: "botao " + classe, onclick: aoClicar }, texto);
const elo = (texto, aoClicar) => h("button", { type: "button", class: "elo", onclick: aoClicar }, texto);

function ocupado(texto) { $("#ocupado-texto").textContent = texto; $("#ocupado").hidden = false; }
function livre() { $("#ocupado").hidden = true; }
let relogioRecado = 0;
function recado(texto) {
  const r = $("#recado");
  r.textContent = texto; r.hidden = false;
  clearTimeout(relogioRecado);
  relogioRecado = setTimeout(() => { r.hidden = true; }, 2600);
}
window.__aviso = recado;  // o aparelho avisa por aqui quando não consegue abrir um arquivo
async function comEspera(texto, tarefa) {
  ocupado(texto);
  try { return await tarefa(); } finally { livre(); }
}
function mostraErro(e) {
  abrirFolha("Não deu certo", [
    aviso("erro", e.message || String(e)),
    e.detalhe ? h("p", { class: "fraco" }, "Detalhe para o suporte: " + e.detalhe) : null,
    botao("Entendi", fecharFolha, "principal"),
  ]);
}

function dinheiroBR(texto) {
  let t = String(texto || "").replace(/[^\d,.]/g, "");
  if (!t) return "";
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  else if ((t.match(/\./g) || []).length > 1) t = t.replace(/\./g, "");
  const n = Number(t);
  if (!isFinite(n)) return String(texto);
  return n.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function entradaDinheiro(valor, aoMudar, grande = false) {
  const e = h("input", { type: "text", inputmode: "decimal", placeholder: "0,00", value: valor || "", class: grande ? "dinheiro" : "", autocomplete: "off" });
  e.addEventListener("input", () => aoMudar(e.value));
  e.addEventListener("blur", () => { e.value = dinheiroBR(e.value); aoMudar(e.value); });
  return e;
}
function entrada(valor, aoMudar, props = {}) {
  const e = h("input", { type: "text", value: valor || "", autocomplete: "off", ...props });
  e.addEventListener("input", () => aoMudar(e.value));
  return e;
}
// CPF 000.000.000-00 e CNPJ 00.000.000/0000-00. O CNPJ alfanumérico (julho de 2026) usa letras
// maiúsculas nas 12 primeiras posições; os dois dígitos finais continuam sendo números.
function mascaraDocumento(valor, soCnpj = false) {
  let c = String(valor || "").toUpperCase().replace(/[^0-9A-Z]/g, "").slice(0, 14);
  if (!soCnpj && c.length <= 11 && /^\d*$/.test(c)) {
    let s = c.slice(0, 3);
    if (c.length > 3) s += "." + c.slice(3, 6);
    if (c.length > 6) s += "." + c.slice(6, 9);
    if (c.length > 9) s += "-" + c.slice(9, 11);
    return s;
  }
  c = c.slice(0, 12) + c.slice(12).replace(/[^0-9]/g, "");
  let s = c.slice(0, 2);
  if (c.length > 2) s += "." + c.slice(2, 5);
  if (c.length > 5) s += "." + c.slice(5, 8);
  if (c.length > 8) s += "/" + c.slice(8, 12);
  if (c.length > 12) s += "-" + c.slice(12, 14);
  return s;
}
// Enquanto a pessoa digita no fim, a máscara acompanha; corrigindo no meio, só ao sair do campo.
function entradaDocumento(valor, aoMudar, soCnpj = false) {
  const e = h("input", { type: "text", value: mascaraDocumento(valor, soCnpj), autocomplete: "off", inputmode: "text", autocapitalize: "characters",
    maxlength: "18", placeholder: soCnpj ? "00.000.000/0000-00" : "000.000.000-00 ou 00.000.000/0000-00" });
  e.addEventListener("input", () => { if (e.selectionStart === e.value.length) e.value = mascaraDocumento(e.value, soCnpj); aoMudar(e.value); });
  e.addEventListener("blur", () => { const m = mascaraDocumento(e.value, soCnpj); if (m !== e.value) { e.value = m; aoMudar(m); } });
  return e;
}
// Comparação sem acento nem maiúsculas (nomes) e só com letras e números (documentos).
const semAcento = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
const soLetrasENumeros = (t) => String(t || "").toUpperCase().replace(/[^0-9A-Z]/g, "");
function lista(itens, vazio) {
  return itens.length ? itens : [h("p", { class: "fraco" }, vazio)];
}

// Campo de cidade com busca
function campoCidade(rotulo, codigo, nome, aoEscolher) {
  const sugestoes = h("div", {});
  const e = h("input", { type: "text", value: nome || "", placeholder: "Digite o nome da cidade", autocomplete: "off" });
  let relogio = 0;
  e.addEventListener("input", () => {
    aoEscolher("", "");
    clearTimeout(relogio);
    relogio = setTimeout(async () => {
      const achados = e.value.trim().length >= 2 ? await api("buscar_municipios", { texto: e.value }) : [];
      sugestoes.replaceChildren(...achados.slice(0, 6).map((m) =>
        h("button", { type: "button", class: "escolha", onclick: () => { e.value = m.nome; sugestoes.replaceChildren(); aoEscolher(m.codigo, m.nome); } }, m.nome)));
    }, 180);
  });
  return h("div", {}, campo(rotulo, e), sugestoes);
}

// --- folha (tela cheia por cima) ---------------------------------------------------------
let aoFecharFolha = null;
function abrirFolha(titulo, corpo, aoFechar = null) {
  aoFecharFolha = aoFechar;
  $("#folha").replaceChildren(
    h("div", { class: "cabeca" }, h("button", { type: "button", onclick: fecharFolha, "aria-label": "Voltar" }, "Voltar"), h("strong", {}, titulo)),
    h("div", { class: "corpo" }, corpo));
  $("#folha").hidden = false;
}
function fecharFolha() {
  if ($("#folha").hidden) return false;
  $("#folha").hidden = true;
  $("#folha").replaceChildren();
  const f = aoFecharFolha; aoFecharFolha = null;
  if (f) f();
  return true;
}
// O botão "voltar" do Android chama isto: fecha a folha, ou volta para a primeira aba.
window.voltar = () => {
  if (!$("#ocupado").hidden) return true;
  if (fecharFolha()) return true;
  if (S.resultado) { novaNota(); return true; }
  if (S.aba !== "nota") { ir("nota"); return true; }
  return false;
};

// --- estado ------------------------------------------------------------------------------
const S = { aba: "nota", estado: null, form: null, id: null, conf: null, resultado: null, mais: false, subaba: "clientes", busca: "" };

function formVazio() {
  return {
    sem_cliente: false,
    cliente: { documento: "", nome: "", email: "", fone: "", endereco: { cep: "", logradouro: "", numero: "", complemento: "", bairro: "", municipio: "", cidade: "" } },
    servico: { codigo: "", descricao: "", nbs: "", ind_op: "", cclass: "", ativ_sn: "", informacoes: "", municipio_prestacao: "", cidade_prestacao: "" },
    valor: "", data: S.estado ? S.estado.hoje : "", desconto: "", iss_retido: false, aliquota_iss: "", ret_irrf: "", ret_csll: "", ret_cp: "", perc_sn: "",
  };
}

async function atualizaEstado() {
  S.estado = await api("estado");
  const selo = $("#selo");
  selo.textContent = S.estado.demonstracao ? "DEMONSTRAÇÃO" : S.estado.teste ? "TESTE" : "PRODUÇÃO";
  selo.className = S.estado.teste || S.estado.demonstracao ? "teste" : "producao";
}

function ir(aba) {
  S.aba = aba;
  for (const b of document.querySelectorAll("#abas button")) b.setAttribute("aria-selected", String(b.dataset.aba === aba));
  desenha();
}

async function desenha() {
  const pagina = $("#pagina");
  const antigo = $("#barra");
  if (antigo) antigo.remove();
  pagina.classList.remove("com-barra");
  const telas = { nota: telaNota, notas: telaNotas, cadastros: telaCadastros, empresa: telaEmpresa };
  try {
    const conteudo = await telas[S.aba]();
    pagina.replaceChildren(...[conteudo].flat().filter(Boolean));
  } catch (e) { pagina.replaceChildren(aviso("erro", e.message)); }
}

const LINK_APK = "https://github.com/amx11/nota-direta/releases/latest";
// Canal de atualização: o aplicativo perguntou ao site e há versão mais nova. O navegador do
// aparelho baixa o APK; a pessoa abre o arquivo e confirma. Os dados continuam no aparelho.
function avisoAtualizacao() {
  const a = S.atualizacao;
  if (!a || !a.tem || S.atualizacaoDepois) return null;
  return h("section", { class: "cartao", id: "atualizacao" },
    h("h2", {}, "Versão " + a.versao + " disponível"),
    a.notas.map((n) => h("p", {}, n)),
    h("p", { class: "fraco" }, "O navegador baixa o arquivo. Abra-o e confirme a instalação: as suas notas e os seus cadastros continuam no aparelho."),
    botao("Baixar a versão " + a.versao, () => abrirLink(a.apk), "principal"),
    h("div", { style: "height:8px" }),
    elo("Agora não", () => { S.atualizacaoDepois = true; desenha(); }));
}
async function procurarAtualizacao() {
  try {
    const a = await comEspera("Procurando versão nova", () => api("atualizacao"));
    S.atualizacao = a; S.atualizacaoDepois = false;
    if (a.tem) { ir("nota"); } else { recado("Você já está na versão mais recente"); }
  } catch (e) { mostraErro(e); }
}

function avisoDemonstracao() {
  if (!S.estado || !S.estado.demonstracao) return null;
  return h("div", { class: "aviso neutro" },
    "Demonstração no navegador: tudo funciona como no aplicativo, mas o envio ao governo é simulado e nada fica guardado ao fechar a página. Para emitir de verdade, instale o aplicativo Android. ",
    h("a", { href: LINK_APK, target: "_blank", rel: "noopener" }, "Baixar o aplicativo"));
}

// --- Nova nota -----------------------------------------------------------------------------
let relogioConferir = 0;
// PIS e COFINS existem para serviços com data até 31/12/2026 (a data-limite vem do núcleo).
function temPisCofins(data) {
  const fim = S.estado && S.estado.fim_pis_cofins;
  return !fim || !data || data < fim;
}
function mudou() {
  clearTimeout(relogioConferir);
  relogioConferir = setTimeout(conferir, 220);
}
async function conferir() {
  if (S.aba !== "nota" || S.resultado) return;
  try { S.conf = await api("conferir", { nota: S.form }); } catch (e) { return; }
  desenhaResumo();
}

function novaNota() {
  S.form = formVazio(); S.id = null; S.resultado = null; S.conf = null; S.mais = false; S.servicoDet = null;
  if (S.aba === "nota") desenha(); else ir("nota");
}

function textoCliente() {
  const c = S.form.cliente;
  if (S.form.sem_cliente) return ["Consumidor sem CPF na nota", ""];
  if (!c.nome && !c.documento) return ["Escolher ou cadastrar o cliente", ""];
  const cidade = c.endereco && c.endereco.cidade ? c.endereco.cidade : "";
  return [c.nome || c.documento, [c.documento, cidade].filter(Boolean).join("  ")];
}

async function telaNota() {
  if (!S.form) S.form = formVazio();
  if (S.resultado) return telaResultado();
  const f = S.form, est = S.estado;
  const simples = est.empresa && est.empresa.regime === "SIMPLES";
  const fora = est.empresa && (est.empresa.regime === "NORMAL" || est.empresa.regime === "REAL");
  const [nomeCli, detCli] = textoCliente();
  if (f.servico.codigo && (!S.servicoDet || S.servicoDet.codigo !== f.servico.codigo)) {
    try { S.servicoDet = await api("detalhes_servico", { codigo: f.servico.codigo }); } catch (e) { S.servicoDet = null; }
  }
  const det = f.servico.codigo ? S.servicoDet : null;
  const onde = det && det.onde.length > 1
    ? campo("Como foi prestado", h("select", { onchange: (e) => { f.servico.ind_op = e.target.value; mudou(); } },
        det.onde.map((o) => h("option", { value: o.codigo, selected: o.codigo === (f.servico.ind_op || det.sugestao.ind_op) }, o.nome))))
    : null;

  const partes = [
    h("h1", {}, S.id ? "Corrigir nota" : "Nova nota"),
    avisoDemonstracao(),
    avisoAtualizacao(),
    est.configurado ? null : h("div", {}, aviso("atencao", "Antes de emitir, cadastre " + est.falta.join(" e ") + "."), botao("Configurar agora", () => ir("empresa"))),
    est.configurado ? null : h("div", { style: "height:16px" }),

    h("section", { class: "folha" },
     h("div", { class: "cabeca-nota" },
      h("div", { class: "quem" }, h("strong", {}, est.empresa ? est.empresa.nome : "Sua empresa"), h("small", {}, est.empresa ? "CNPJ " + est.empresa.documento : "Cadastre em Empresa")),
      h("div", { class: "tipo" }, h("strong", {}, "NFS-e"), h("small", {}, est.teste ? "ambiente de teste" : "produção"))),
     h("div", { class: "bloco" },
      passo(1, "Para quem"),
      h("button", { type: "button", class: "escolha" + (nomeCli.startsWith("Escolher") ? " vazio" : ""), onclick: folhaCliente }, nomeCli, detCli ? h("small", {}, detCli) : null),
      h("label", { class: "marcar" }, h("input", { type: "checkbox", checked: f.sem_cliente, onchange: (e) => { f.sem_cliente = e.target.checked; desenha(); } }), "Não identificar o cliente")),
     h("div", { class: "bloco" },
      passo(2, "O que foi feito"),
      h("button", { type: "button", class: "escolha" + (det ? "" : " vazio"), onclick: folhaServico },
        det ? (f.servico.apelido || "Serviço " + det.formatado) : "Escolher o serviço", det ? h("small", {}, (f.servico.apelido ? det.formatado + "  " : "") + det.descricao) : null),
      campo("Descrição na nota", h("textarea", { placeholder: "Descreva o serviço como quer que apareça na nota", oninput: (e) => { f.servico.descricao = e.target.value; mudou(); } }, f.servico.descricao)),
      h("div", { class: "linha" },
        campo("Data do serviço", h("input", { type: "date", value: f.data, max: est.hoje, onchange: (e) => { f.data = e.target.value; const pc = $("#pc-retidos"); if (pc) pc.hidden = !temPisCofins(f.data); mudou(); } }))),
      onde),
     h("div", { class: "bloco" },
      passo(3, "Quanto"),
      campo("Valor do serviço (R$)", entradaDinheiro(f.valor, (v) => { f.valor = v; mudou(); }, true)))),

    elo(S.mais ? "Esconder as opções extras" : "Mais opções (desconto, retenção, observações)", () => { S.mais = !S.mais; desenha(); }),
    S.mais ? h("section", { class: "cartao" },
      h("h2", {}, "Mais opções"),
      campo("Desconto (R$)", entradaDinheiro(f.desconto, (v) => { f.desconto = v; mudou(); })),
      campoCidade("Cidade onde o serviço foi prestado (em branco: a da empresa)", f.servico.municipio_prestacao, f.servico.cidade_prestacao,
        (cod, nome) => { f.servico.municipio_prestacao = cod; f.servico.cidade_prestacao = nome; mudou(); }),
      simples || fora ? h("label", { class: "marcar" }, h("input", { type: "checkbox", checked: f.iss_retido, onchange: (e) => { f.iss_retido = e.target.checked; desenha(); } }), "O cliente retém o ISS") : null,
      simples && f.iss_retido ? campo("Alíquota do ISS retido (%). Em branco, o aplicativo calcula", entrada(f.aliquota_iss, (v) => { f.aliquota_iss = v; mudou(); }, { inputmode: "decimal", placeholder: "0,00" })) : null,
      simples || fora ? h("div", { class: "linha" },
        campo("IRRF retido", entradaDinheiro(f.ret_irrf, (v) => { f.ret_irrf = v; mudou(); })),
        campo("CSLL retida", entradaDinheiro(f.ret_csll, (v) => { f.ret_csll = v; mudou(); })),
        campo("INSS retido", entradaDinheiro(f.ret_cp, (v) => { f.ret_cp = v; mudou(); }))) : null,
      fora ? h("label", { class: "marcar", id: "pc-retidos", hidden: !temPisCofins(f.data) }, h("input", { type: "checkbox", checked: !!f.pis_cofins_retidos, onchange: (e) => { f.pis_cofins_retidos = e.target.checked; mudou(); } }), "O cliente reteve PIS e COFINS") : null,
      fora ? h("label", { class: "marcar" }, h("input", { type: "checkbox", checked: !!f.informar_aliquota, onchange: (e) => { f.informar_aliquota = e.target.checked; mudou(); } }), "Informar a alíquota do ISS na nota (só para cidade que não está ativa no sistema nacional)") : null,
      det && det.nbs.length ? campo("Código NBS", h("select", { onchange: (e) => { f.servico.nbs = e.target.value; mudou(); } },
        det.nbs.map((n) => h("option", { value: n.codigo, selected: n.codigo === (f.servico.nbs || det.sugestao.nbs) }, n.nome)))) : null,
      campo("Observações na nota", h("textarea", { oninput: (e) => { f.servico.informacoes = e.target.value; mudou(); } }, f.servico.informacoes))) : null,

    h("section", { class: "cartao", id: "resumo" }),
    S.id || f.valor || f.servico.codigo ? h("div", { class: "botoes lado" }, botao("Salvar rascunho", salvarRascunho), botao("Limpar", novaNota)) : null,
  ];
  setTimeout(() => {
    $("#pagina").classList.add("com-barra");
    document.body.append(h("div", { id: "barra" }, h("div", { class: "interno" },
      h("div", { class: "total" }, h("small", {}, "Valor da nota"), h("strong", { id: "barra-valor" }, "R$ 0,00")),
      h("button", { type: "button", class: "botao principal", id: "emitir", disabled: true, onclick: emitir }, est.demonstracao ? "Simular" : est.teste ? "Emitir teste" : "Emitir"))));
    conferir();
  }, 0);
  return partes;
}

function desenhaResumo() {
  const r = S.conf, alvo = $("#resumo");
  if (!r || !alvo) return;
  const bv = $("#barra-valor"), be = $("#emitir");
  if (bv) bv.textContent = r.valor;
  if (be) be.disabled = !r.pode_emitir;
  alvo.replaceChildren(
    h("h2", {}, "Resumo"),
    ...r.tributos.map((t) => h("p", { class: "fraco" }, t)),
    r.detalhe && r.detalhe.length ? h("dl", { class: "dados" }, r.detalhe.map((d) => h("div", {}, h("dt", {}, d.nome + "  " + d.perc), h("dd", {}, d.valor)))) : null,
    r.liquido ? h("dl", { class: "dados" }, h("div", {}, h("dt", {}, "Você recebe"), h("dd", {}, h("strong", {}, r.liquido)))) : null,
    r.total_cliente ? h("dl", { class: "dados" }, h("div", {}, h("dt", {}, "Total para o cliente, com CBS e IBS"), h("dd", {}, h("strong", {}, r.total_cliente)))) : null,
    aviso("atencao", r.alerta),
    r.motivo_endereco ? aviso("neutro", "Esta nota precisa do cliente identificado, com endereço: " + r.motivo_endereco + ".") : null,
    r.problemas.length ? aviso("atencao", "Falta para emitir:\n" + r.problemas.slice(0, 6).map((p) => "- " + p.texto).join("\n")) : null,
    r.avisos.length ? aviso("neutro", r.avisos.join("\n")) : null,
    S.estado.demonstracao ? h("p", { class: "fraco" }, "Demonstração: o envio ao governo é simulado.")
      : S.estado.teste ? h("p", { class: "fraco" }, "Ambiente de teste: a nota não tem valor fiscal.") : null);
}

async function salvarRascunho() {
  try {
    const r = await api("salvar_rascunho", { nota: S.form, id: S.id });
    S.id = r.id;
    recado("Rascunho salvo em Notas");
  } catch (e) { mostraErro(e); }
}

async function emitir() {
  try {
    const r = await comEspera(S.estado.demonstracao ? "Assinando a nota e simulando o envio" : "Assinando e enviando a nota ao governo", () => api("emitir", { nota: S.form, id: S.id }));
    S.id = r.id;
    if (!r.ok && r.situacao === "rascunho" && r.problemas.length) {
      abrirFolha("Dados para corrigir", [aviso("atencao", r.problemas.map((p) => "- " + p.texto).join("\n")), botao("Voltar e corrigir", fecharFolha, "principal")]);
      return conferir();
    }
    S.resultado = r;
    await atualizaEstado();
    desenha();
  } catch (e) { mostraErro(e); }
}

function telaResultado() {
  const r = S.resultado;
  const emitida = r.ok && r.situacao === "autorizada";
  if (emitida) {
    return [
      h("h1", {}, r.demonstracao ? "Nota de demonstração" : "Nota emitida" + (r.teste ? " (teste)" : "")),
      h("div", { class: "carimbo " + (r.demonstracao || r.teste ? "demo" : "emitida") }, r.demonstracao ? "Demonstração" : r.teste ? "Teste" : "Emitida"),
      r.numero ? h("span", { class: "numerador" }, "Nº " + String(r.numero).padStart(6, "0")) : null,
      r.demonstracao ? aviso("atencao", "Simulação: esta nota NÃO foi enviada ao governo e não tem valor fiscal. No aplicativo Android ela é enviada de verdade.")
        : aviso(r.teste ? "atencao" : "certo", r.texto + (r.teste ? " Emitida no ambiente de teste: não tem valor fiscal." : " O governo já registrou a nota.")),
      h("section", { class: "cartao" },
        h("dl", { class: "dados" },
          h("div", {}, h("dt", {}, "Número"), h("dd", {}, r.numero)),
          h("div", {}, h("dt", {}, "Cliente"), h("dd", {}, r.cliente)),
          h("div", {}, h("dt", {}, "Valor"), h("dd", {}, r.valor)),
          h("div", {}, h("dt", {}, "Chave de acesso"), h("dd", {}, r.chave))),
        r.mensagens.length ? aviso("neutro", "Avisos do governo:\n" + r.mensagens.join("\n")) : null,
        h("div", { class: "botoes" },
          window.PonteWeb ? null : botao("Enviar a nota ao cliente", () => arquivo(r.id, "pdf", "compartilhar"), "principal"),
          botao("Abrir o PDF", () => arquivo(r.id, "pdf", "abrir"), window.PonteWeb ? "principal" : ""),
          botao("Copiar a chave de acesso", () => { nativo("copiar", r.chave); recado("Chave copiada"); }))),
      botao("Emitir outra nota", novaNota),
    ];
  }
  if (r.situacao === "incerta") {
    return [
      h("h1", {}, "Sem resposta do governo"),
      h("div", { class: "carimbo espera" }, "Aguardando"),
      aviso("atencao", r.texto),
      h("section", { class: "cartao" },
        h("p", {}, "A nota ficou guardada com o número reservado. Nada será enviado em dobro."),
        r.mensagens.length ? h("p", { class: "fraco" }, r.mensagens.join("\n")) : null,
        botao("Conferir com o governo", () => resolver(r.id), "principal")),
      botao("Emitir outra nota", novaNota),
    ];
  }
  return [
    h("h1", {}, "A nota não foi emitida"),
    h("div", { class: "carimbo recusada" }, "Recusada"),
    aviso("erro", r.texto),
    h("section", { class: "cartao" },
      r.mensagens.length ? h("p", {}, h("strong", {}, "Motivo informado")) : null,
      ...r.mensagens.map((m) => h("p", {}, m)),
      r.dicas.length ? aviso("neutro", "O que fazer:\n" + r.dicas.map((d) => "- " + d).join("\n")) : null,
      botao("Voltar e corrigir", () => { S.resultado = null; desenha(); }, "principal")),
    botao("Emitir outra nota", novaNota),
  ];
}

async function resolver(id) {
  try {
    const r = await comEspera("Perguntando ao governo se a nota foi gerada", () => api("resolver", { id }));
    fecharFolha();
    S.resultado = r; S.id = r.id;
    await atualizaEstado();
    ir("nota");
  } catch (e) { mostraErro(e); }
}

async function arquivo(id, tipo, acao) {
  try {
    const a = await api(tipo === "pdf" ? "arquivo_pdf" : "arquivo_xml", { id });
    nativo(acao, a.caminho, tipo === "pdf" ? "application/pdf" : "application/xml", a.nome);
  } catch (e) { mostraErro(e); }
}

// --- folha do cliente ------------------------------------------------------------------------
async function folhaCliente() {
  let c = JSON.parse(JSON.stringify(S.form.cliente));
  const salvos = await api("clientes");
  const situacao = h("p", { class: "fraco" });
  const erro = h("div", {});
  // Memória de clientes: quem já foi cadastrado aparece como sugestão enquanto se digita o nome
  // ou o documento; um toque preenche a ficha inteira.
  const sugDocumento = h("div", { class: "sugestoes" }), sugNome = h("div", { class: "sugestoes" });
  const sugere = (caixa, texto, porDocumento) => {
    const t = porDocumento ? soLetrasENumeros(texto) : semAcento(texto);
    const itens = t.length < (porDocumento ? 3 : 2) ? [] : salvos.filter((s) =>
      (porDocumento ? soLetrasENumeros(s.documento).includes(t) : semAcento(s.nome).includes(t))
      && !(soLetrasENumeros(s.documento) === soLetrasENumeros(c.documento) && s.nome === c.nome)).slice(0, 4);
    (porDocumento ? sugNome : sugDocumento).replaceChildren();
    caixa.replaceChildren(...(itens.length ? [h("p", { class: "fraco" }, "Já cadastrado. Toque para preencher:")] : []),
      ...itens.map((s) => h("button", { type: "button", class: "escolha", onclick: () => {
        c = JSON.parse(JSON.stringify(s));
        desenhaForm();
        situacao.textContent = "Dados preenchidos com o cadastro de " + (s.nome || s.documento) + ".";
      } }, s.nome || s.documento, h("small", {}, [s.documento, s.endereco.cidade].filter(Boolean).join("  ")))));
  };
  const desenhaForm = (foco) => {
    sugDocumento.replaceChildren(); sugNome.replaceChildren();
    const ehCnpj = c.documento.replace(/[^0-9A-Za-z]/g, "").length === 14;
    const e = c.endereco;
    alvo.replaceChildren(
      campo("CPF ou CNPJ", entradaDocumento(c.documento, (v) => { const antes = ehCnpj; c.documento = v; sugere(sugDocumento, v, true); if ((v.replace(/[^0-9A-Za-z]/g, "").length === 14) !== antes) desenhaForm("documento"); })),
      sugDocumento,
      ehCnpj ? botao("Buscar dados do CNPJ", buscaCnpj) : null,
      situacao,
      campo("Nome ou razão social", entrada(c.nome, (v) => { c.nome = v; sugere(sugNome, v, false); })),
      sugNome,
      h("div", { class: "linha" },
        campo("E-mail (opcional)", entrada(c.email, (v) => { c.email = v; }, { type: "email", inputmode: "email" })),
        campo("Telefone (opcional)", entrada(c.fone, (v) => { c.fone = v; }, { type: "tel", inputmode: "tel" }))),
      h("h2", {}, "Endereço"),
      h("p", { class: "fraco" }, "Obrigatório para cliente com CNPJ e para serviços com imposto na cidade do cliente."),
      h("div", { class: "linha" },
        h("div", { class: "estreito" }, campo("CEP", entrada(e.cep_formatado || e.cep, buscaCep, { inputmode: "numeric", placeholder: "00000-000", maxlength: "9" }))),
        campo("Número", entrada(e.numero, (v) => { e.numero = v; }))),
      campo("Rua", entrada(e.logradouro, (v) => { e.logradouro = v; })),
      h("div", { class: "linha" },
        campo("Complemento", entrada(e.complemento, (v) => { e.complemento = v; })),
        campo("Bairro", entrada(e.bairro, (v) => { e.bairro = v; }))),
      campoCidade("Cidade", e.municipio, e.cidade, (cod, nome) => { e.municipio = cod; e.cidade = nome; }),
      erro,
      botao("Usar este cliente", usar, "principal"));
    // A ficha é redesenhada quando o documento vira CNPJ (aparece "Buscar dados do CNPJ"): o cursor volta ao campo.
    if (foco === "documento") { const campoDoc = alvo.querySelector("input"); campoDoc.focus(); campoDoc.setSelectionRange(campoDoc.value.length, campoDoc.value.length); sugere(sugDocumento, c.documento, true); }
  };
  const buscaCep = async (v) => {
    c.endereco.cep = v; c.endereco.cep_formatado = v;
    if (v.replace(/\D/g, "").length !== 8) return;
    situacao.textContent = "Buscando o endereço do CEP";
    const e = await api("buscar_cep", { cep: v }).catch(() => null);
    situacao.textContent = e ? "" : "CEP não encontrado na busca: preencha o endereço à mão.";
    if (!e) return;
    Object.assign(c.endereco, { logradouro: c.endereco.logradouro || e.logradouro, bairro: c.endereco.bairro || e.bairro, municipio: e.municipio, cidade: e.cidade });
    desenhaForm();
  };
  const buscaCnpj = async () => {
    situacao.textContent = "Buscando os dados do CNPJ";
    const e = await api("buscar_cnpj", { cnpj: c.documento }).catch(() => null);
    if (!e) { situacao.textContent = "Não foi possível buscar agora. Preencha à mão."; return; }
    c.nome = e.nome; c.email = c.email || e.email; c.fone = c.fone || e.fone;
    if (e.endereco) c.endereco = e.endereco;
    desenhaForm();
    situacao.textContent = e.situacao ? "Situação no cadastro: " + e.situacao + "." : "";
  };
  const usar = () => {
    if (!c.nome.trim() && !c.documento.trim()) { erro.replaceChildren(aviso("erro", "Informe o nome ou o CPF/CNPJ.")); return; }
    S.form.cliente = c; S.form.sem_cliente = false;
    fecharFolha(); desenha();
  };
  const alvo = h("div", {});
  const filtro = h("input", { type: "search", placeholder: "Procurar cliente já cadastrado" });
  const achados = h("div", {});
  const mostraSalvos = () => {
    const t = filtro.value.trim().toLowerCase();
    const itens = salvos.filter((s) => !t || s.nome.toLowerCase().includes(t) || s.documento.includes(t)).slice(0, t ? 20 : 5);
    achados.replaceChildren(...itens.map((s) => h("button", { type: "button", class: "escolha", onclick: () => { S.form.cliente = s; S.form.sem_cliente = false; fecharFolha(); desenha(); } },
      s.nome, h("small", {}, [s.documento, s.endereco.cidade].filter(Boolean).join("  ")))));
  };
  filtro.addEventListener("input", mostraSalvos);
  desenhaForm(); mostraSalvos();
  abrirFolha("Cliente", [salvos.length ? h("section", { class: "cartao" }, h("h2", {}, "Clientes cadastrados"), filtro, h("div", { style: "height:12px" }), achados) : null,
    h("section", { class: "cartao" }, h("h2", {}, salvos.length ? "Ou preencha" : "Dados do cliente"), alvo)]);
}

// --- folha do serviço --------------------------------------------------------------------------
async function folhaServico() {
  const meus = await api("servicos");
  const achados = h("div", {});
  const busca = h("input", { type: "search", placeholder: "Ex.: cabelo, limpeza, aula, sistema" });
  const escolhe = (codigo, dados = {}) => {
    S.form.servico = { ...S.form.servico, codigo, nbs: dados.nbs || "", ind_op: dados.ind_op || "", cclass: dados.cclass || "", ativ_sn: dados.ativ_sn || "", apelido: dados.apelido || "" };
    if (dados.descricao) S.form.servico.descricao = dados.descricao;
    else if (!S.form.servico.descricao && dados.apelido) S.form.servico.descricao = dados.apelido;
    if (dados.valor && !S.form.valor) S.form.valor = dados.valor;
    S.servicoDet = null;
    fecharFolha(); desenha();
  };
  let relogio = 0;
  const procura = () => {
    clearTimeout(relogio);
    relogio = setTimeout(async () => {
      const r = busca.value.trim() ? await api("buscar_servicos", { texto: busca.value }) : [];
      achados.replaceChildren(...(busca.value.trim() && !r.length ? [h("p", { class: "fraco" }, "Nada encontrado. Tente outra palavra.")] : r.slice(0, 30).map((s) =>
        h("button", { type: "button", class: "escolha", onclick: () => escolhe(s.codigo) }, s.formatado, h("small", {}, s.descricao)))));
    }, 200);
  };
  busca.addEventListener("input", procura);
  abrirFolha("Serviço", [
    meus.length ? h("section", { class: "cartao" }, h("h2", {}, "Meus serviços"),
      meus.map((s) => h("button", { type: "button", class: "escolha", onclick: () => escolhe(s.codigo, s) }, s.apelido, h("small", {}, [s.formatado, s.valor_formatado].filter(Boolean).join("  "))))) : null,
    h("section", { class: "cartao" }, h("h2", {}, "Procurar na lista nacional"),
      h("p", { class: "fraco" }, "Digite uma palavra do que você faz. A lista é a oficial, a mesma da prefeitura e da Receita."), busca, h("div", { style: "height:12px" }), achados),
  ]);
}

// --- Notas ----------------------------------------------------------------------------------------
async function telaNotas() {
  const notas = await api("notas", { busca: S.busca });
  const filtro = h("input", { type: "search", placeholder: "Procurar por cliente, descrição ou número", value: S.busca });
  let relogio = 0;
  filtro.addEventListener("input", () => { clearTimeout(relogio); relogio = setTimeout(async () => { S.busca = filtro.value; await desenha(); const f = $("#pagina input[type=search]"); if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); } }, 300); });
  return [
    h("h1", {}, "Notas"),
    h("p", { class: "fraco" }, "Emitido neste mês: " + S.estado.total_mes + (S.estado.teste ? " (ambiente de teste)" : "")),
    filtro, h("div", { style: "height:12px" }),
    ...lista(notas.map((n) => h("button", { type: "button", class: "item", onclick: () => folhaNota(n.id) },
      h("div", { class: "cima" }, h("span", {}, n.cliente), h("span", {}, n.valor)),
      h("div", { class: "baixo" }, h("span", {}, [n.data, n.numero ? "nº " + n.numero : "", n.descricao].filter(Boolean).join("  ")), h("span", { class: "sit-" + n.situacao }, n.nome_situacao)))),
      S.busca ? "Nenhuma nota encontrada." : "Nenhuma nota por aqui ainda. Emita a primeira em Nova nota."),
  ];
}

async function folhaNota(id) {
  let n;
  try { n = await api("nota", { id }); } catch (e) { return mostraErro(e); }
  const s = n.situacao;
  const emitida = s === "autorizada" || s === "cancelada";
  abrirFolha("Nota" + (n.numero ? " nº " + n.numero : ""), [
    h("section", { class: "cartao" },
      h("dl", { class: "dados" },
        h("div", {}, h("dt", {}, "Situação"), h("dd", { class: "sit-" + s }, n.nome_situacao + (n.teste ? " (teste)" : ""))),
        h("div", {}, h("dt", {}, "Data"), h("dd", {}, n.data)),
        h("div", {}, h("dt", {}, "Cliente"), h("dd", {}, [n.cliente, n.documento].filter(Boolean).join("  "))),
        h("div", {}, h("dt", {}, "Serviço"), h("dd", {}, n.descricao)),
        h("div", {}, h("dt", {}, "Valor"), h("dd", {}, n.valor)),
        n.chave ? h("div", {}, h("dt", {}, "Chave"), h("dd", {}, n.chave)) : null),
      s === "rejeitada" ? aviso("erro", "Recusada pelo governo:\n" + (n.mensagens.join("\n") || "motivo não informado")) : null,
      n.dicas.length ? aviso("neutro", "O que fazer:\n" + n.dicas.map((d) => "- " + d).join("\n")) : null,
      s === "incerta" || s === "enviando" ? aviso("atencao", "Enviada sem resposta. Use Conferir com o governo: o aplicativo descobre se ela foi gerada e não emite em dobro.") : null,
      s === "cancelada" && n.mensagens.length ? aviso("neutro", n.mensagens.join("\n")) : null,
      h("div", { class: "botoes" },
        emitida ? botao("Enviar a nota ao cliente", () => arquivo(id, "pdf", "compartilhar"), "principal") : null,
        emitida ? botao("Abrir o PDF", () => arquivo(id, "pdf", "abrir")) : null,
        emitida ? botao("Enviar o XML", () => arquivo(id, "xml", "compartilhar")) : null,
        n.chave ? botao("Copiar a chave de acesso", () => { nativo("copiar", n.chave); recado("Chave copiada"); }) : null,
        s === "rejeitada" || s === "rascunho" ? botao("Corrigir e enviar", () => { S.form = n.formulario; S.id = id; S.resultado = null; S.servicoDet = null; fecharFolha(); ir("nota"); }, "principal") : null,
        s === "incerta" || s === "enviando" ? botao("Conferir com o governo", () => resolver(id), "principal") : null,
        botao("Usar como modelo para outra nota", () => { S.form = { ...n.formulario, data: S.estado.hoje }; S.id = null; S.resultado = null; S.servicoDet = null; fecharFolha(); ir("nota"); }),
        s === "rejeitada" || s === "rascunho" ? botao("Apagar", async () => { await api("apagar_nota", { id }).catch(mostraErro); fecharFolha(); desenha(); }, "perigo") : null,
        s === "autorizada" ? botao("Cancelar esta nota", () => folhaCancelar(id, n.numero), "perigo") : null)),
  ]);
}

function folhaCancelar(id, numero) {
  let motivo = S.estado.motivos_cancelamento[0].codigo, texto = "";
  const erro = h("div", {});
  abrirFolha("Cancelar nota", [h("section", { class: "cartao" },
    h("p", {}, "O cancelamento da nota nº " + numero + " é registrado no governo e não pode ser desfeito. A prefeitura define o prazo em que ele é aceito."),
    campo("Motivo", h("select", { onchange: (e) => { motivo = e.target.value; } }, S.estado.motivos_cancelamento.map((m) => h("option", { value: m.codigo }, m.nome)))),
    campo("Explicação (mínimo de 15 letras)", h("textarea", { oninput: (e) => { texto = e.target.value; } })),
    erro,
    h("div", { class: "botoes" },
      botao("Cancelar a nota", async () => {
        if (texto.trim().length < 15) { erro.replaceChildren(aviso("erro", "Explique o motivo com pelo menos 15 letras.")); return; }
        try {
          const r = await comEspera("Registrando o cancelamento no governo", () => api("cancelar", { id, motivo, texto }));
          if (!r.ok) { erro.replaceChildren(aviso("erro", r.texto + "\n" + r.mensagens.join("\n"))); return; }
          fecharFolha(); recado("Nota cancelada"); await atualizaEstado(); desenha();
        } catch (e) { mostraErro(e); }
      }, "perigo"),
      botao("Não cancelar", fecharFolha)))]);
}

// --- Cadastros ----------------------------------------------------------------------------------------
async function telaCadastros() {
  const sub = h("div", { class: "subabas", role: "tablist" },
    ["clientes", "servicos"].map((k) => h("button", { type: "button", role: "tab", "aria-selected": String(S.subaba === k), onclick: () => { S.subaba = k; desenha(); } }, k === "clientes" ? "Clientes" : "Meus serviços")));
  if (S.subaba === "clientes") {
    const cs = await api("clientes");
    return [h("h1", {}, "Cadastros"), sub,
      ...lista(cs.map((c) => h("button", { type: "button", class: "item", onclick: () => folhaEditarCliente(c) },
        h("div", { class: "cima" }, h("span", {}, c.nome)), h("div", { class: "baixo" }, h("span", {}, [c.documento, c.endereco.cidade].filter(Boolean).join("  "))))),
        "Nenhum cliente ainda. Quem recebe nota fica salvo aqui sozinho.")];
  }
  const ss = await api("servicos");
  return [h("h1", {}, "Cadastros"), sub, botao("Novo serviço", () => folhaEditarServico(null), "principal"), h("div", { style: "height:12px" }),
    ...lista(ss.map((s) => h("button", { type: "button", class: "item", onclick: () => folhaEditarServico(s) },
      h("div", { class: "cima" }, h("span", {}, s.apelido), h("span", {}, s.valor_formatado)), h("div", { class: "baixo" }, h("span", {}, s.formatado + "  " + s.oficial)))),
      "Cadastre uma vez o que você faz; na hora da nota é só escolher.")];
}

function folhaEditarCliente(c) {
  abrirFolha("Cliente", [h("section", { class: "cartao" },
    h("dl", { class: "dados" },
      h("div", {}, h("dt", {}, "Nome"), h("dd", {}, c.nome)),
      c.documento ? h("div", {}, h("dt", {}, c.tipo || "Documento"), h("dd", {}, c.documento)) : null,
      c.email ? h("div", {}, h("dt", {}, "E-mail"), h("dd", {}, c.email)) : null,
      c.fone ? h("div", {}, h("dt", {}, "Telefone"), h("dd", {}, c.fone)) : null,
      c.endereco.cidade ? h("div", {}, h("dt", {}, "Endereço"), h("dd", {}, [c.endereco.logradouro, c.endereco.numero, c.endereco.bairro, c.endereco.cidade].filter(Boolean).join(", "))) : null),
    h("div", { class: "botoes" },
      botao("Emitir nota para este cliente", () => { if (!S.form || S.resultado) { S.form = formVazio(); S.id = null; S.resultado = null; } S.form.cliente = c; S.form.sem_cliente = false; fecharFolha(); ir("nota"); }, "principal"),
      botao("Apagar do cadastro", async () => { await api("apagar_cliente", { id: c.id }).catch(mostraErro); fecharFolha(); desenha(); }, "perigo")))]);
}

async function folhaEditarServico(s) {
  const d = s ? { ...s } : { apelido: "", codigo: "", descricao: "", valor: "", nbs: "", ind_op: "", cclass: "" };
  const erro = h("div", {});
  const corpo = h("section", { class: "cartao" });
  const achados = h("div", {});
  const monta = async () => {
    const det = d.codigo ? await api("detalhes_servico", { codigo: d.codigo }).catch(() => null) : null;
    const busca = h("input", { type: "search", placeholder: "Ex.: cabelo, limpeza, aula, sistema" });
    let relogio = 0;
    busca.addEventListener("input", () => { clearTimeout(relogio); relogio = setTimeout(async () => {
      const r = busca.value.trim() ? await api("buscar_servicos", { texto: busca.value }) : [];
      achados.replaceChildren(...r.slice(0, 20).map((x) => h("button", { type: "button", class: "escolha", onclick: () => { d.codigo = x.codigo; d.nbs = ""; d.ind_op = ""; d.cclass = ""; achados.replaceChildren(); monta(); } }, x.formatado, h("small", {}, x.descricao))));
    }, 200); });
    corpo.replaceChildren(
      campo("Nome do serviço (como você chama)", entrada(d.apelido, (v) => { d.apelido = v; }, { placeholder: "Ex.: Corte de cabelo" })),
      det ? h("div", { class: "escolha" }, det.formatado, h("small", {}, det.descricao)) : null,
      campo(det ? "Trocar o serviço da lista nacional" : "Procurar na lista nacional", busca), achados,
      campo("Descrição que sai na nota", h("textarea", { oninput: (e) => { d.descricao = e.target.value; } }, d.descricao)),
      campo("Valor habitual (opcional)", entradaDinheiro(d.valor, (v) => { d.valor = v; })),
      det && det.onde.length > 1 ? campo("Como é prestado", h("select", { onchange: (e) => { d.ind_op = e.target.value; } }, det.onde.map((o) => h("option", { value: o.codigo, selected: o.codigo === (d.ind_op || det.sugestao.ind_op) }, o.nome)))) : null,
      det && det.nbs.length ? campo("Código NBS", h("select", { onchange: (e) => { d.nbs = e.target.value; } }, det.nbs.map((n) => h("option", { value: n.codigo, selected: n.codigo === (d.nbs || det.sugestao.nbs) }, n.nome)))) : null,
      erro,
      h("div", { class: "botoes" },
        botao("Salvar", async () => {
          try { await api("salvar_servico", { servico: d, id: s ? s.id : null }); fecharFolha(); desenha(); }
          catch (e) { erro.replaceChildren(aviso("erro", e.message)); }
        }, "principal"),
        s ? botao("Apagar", async () => { await api("apagar_servico", { id: s.id }).catch(mostraErro); fecharFolha(); desenha(); }, "perigo") : null));
  };
  await monta();
  abrirFolha(s ? "Serviço" : "Novo serviço", [corpo]);
}

// --- Empresa -----------------------------------------------------------------------------------------
async function telaEmpresa() {
  await atualizaEstado();
  const est = S.estado, c = est.certificado;
  const d = S.empresa = {
    documento: est.empresa ? est.empresa.documento : "", nome: est.empresa ? est.empresa.nome : "", regime: est.empresa ? est.empresa.regime : "MEI",
    municipio: est.empresa ? est.empresa.municipio : "", cidade: est.empresa ? est.empresa.cidade : "",
    inscricao_municipal: est.empresa ? est.empresa.inscricao_municipal : "", fone: est.empresa ? est.empresa.fone : "", email: est.empresa ? est.empresa.email : "",
    serie: est.empresa ? est.empresa.serie : "1", numero_inicial: String(est.numero_inicial), ambiente: est.ambiente, rbt12: est.rbt12, folha12: est.folha12,
    assinatura: est.assinatura, leiaute_r4: est.leiaute_r4,
    aliq_iss: est.empresa ? est.empresa.aliq_iss : "", aliq_pis: est.empresa ? est.empresa.aliq_pis : "0,65", aliq_cofins: est.empresa ? est.empresa.aliq_cofins : "3,00",
    ...(S.empresaPendente || {}),
  };
  S.empresaPendente = null;
  const erro = h("div", {}), situacao = h("p", { class: "fraco", id: "regime-descoberto" }, S.avisoRegime || ""), teste = h("div", {}), simplesTxt = h("div", {});
  S.avisoRegime = "";
  const blocoSimples = h("section", { class: "cartao", hidden: d.regime !== "SIMPLES" },
    h("h2", {}, "Faturamento para o cálculo do Simples"),
    h("p", { class: "fraco" }, "Com a receita dos últimos 12 meses o aplicativo calcula a alíquota efetiva (LC 123/2006). A folha só é usada nas atividades sujeitas ao fator R."),
    campo("Receita bruta dos últimos 12 meses (R$)", entradaDinheiro(d.rbt12, (v) => { d.rbt12 = v; simula(); })),
    campo("Folha de salários dos últimos 12 meses (R$)", entradaDinheiro(d.folha12, (v) => { d.folha12 = v; simula(); })),
    simplesTxt);
  const NOME_REGIME = { MEI: "MEI", SIMPLES: "Simples Nacional", NORMAL: "Lucro Presumido", REAL: "Lucro Real" };
  // Fora do Simples (lucro presumido ou lucro real): as alíquotas da empresa. O padrão de PIS e COFINS muda com o regime.
  const PADRAO_FORA = { NORMAL: ["0,65", "3,00"], REAL: ["1,65", "7,60"] };
  const foraDoSimples = () => d.regime === "NORMAL" || d.regime === "REAL";
  const tituloAliq = h("h2", {}), textoAliq = h("p", { class: "fraco" });
  const escreveAliq = () => {
    tituloAliq.textContent = d.regime === "REAL" ? "Alíquotas do lucro real" : "Alíquotas do lucro presumido";
    textoAliq.textContent = "Entram na estimativa de tributos que vai em cada nota. O ISS é o da sua cidade para o seu serviço, de 2% a 5%. "
      + "PIS e COFINS só valem para serviços com data até 31/12/2026: de 2027 em diante deixam de existir, e a CBS e o IBS passam a ser somados ao preço. " + (d.regime === "REAL"
      ? "PIS e COFINS já vêm com o padrão do regime não cumulativo (1,65 e 7,60); se a sua atividade continua no cumulativo, use 0,65 e 3,00. O IRPJ e a CSLL não entram na nota: incidem sobre o lucro do período."
      : "PIS e COFINS já vêm com o padrão do lucro presumido (0,65 e 3,00).");
  };
  escreveAliq();
  const blocoPresumido = h("section", { class: "cartao", hidden: !foraDoSimples() },
    tituloAliq,
    textoAliq,
    h("div", { class: "linha" },
      campo("ISS (%)", entrada(d.aliq_iss, (v) => { d.aliq_iss = v; }, { inputmode: "decimal", placeholder: "0,00" })),
      campo("PIS (%)", entrada(d.aliq_pis, (v) => { d.aliq_pis = v; }, { inputmode: "decimal", placeholder: "0,65", id: "aliq-pis" })),
      campo("COFINS (%)", entrada(d.aliq_cofins, (v) => { d.aliq_cofins = v; }, { inputmode: "decimal", placeholder: "3,00", id: "aliq-cofins" }))));
  // Trocar entre presumido e real troca o padrão de PIS e COFINS, a não ser que a pessoa já tenha digitado outro valor.
  const aoTrocarRegime = (antes) => {
    const era = PADRAO_FORA[antes], fica = PADRAO_FORA[d.regime];
    if (fica && (!era || (d.aliq_pis === era[0] && d.aliq_cofins === era[1]) || !d.aliq_pis)) {
      [d.aliq_pis, d.aliq_cofins] = fica;
      blocoPresumido.querySelector("#aliq-pis").value = fica[0]; blocoPresumido.querySelector("#aliq-cofins").value = fica[1];
    }
    escreveAliq();
  };
  let relogio = 0;
  const simula = () => { clearTimeout(relogio); relogio = setTimeout(async () => {
    const r = await api("simular_simples", { rbt12: d.rbt12, folha12: d.folha12 }).catch(() => ({ linhas: [] }));
    simplesTxt.replaceChildren(...r.linhas.map((l) => h("p", { class: "fraco" }, l)));
  }, 250); };
  if (d.regime === "SIMPLES") simula();
  const buscaCnpj = async () => {
    situacao.textContent = "Buscando os dados do CNPJ";
    const e = await api("buscar_cnpj", { cnpj: d.documento }).catch(() => null);
    if (!e) { situacao.textContent = "Não foi possível buscar agora. Preencha à mão."; return; }
    // O regime vem descoberto pelo CNPJ (MEI e Simples pelo cadastro; lucro real ou presumido pela última
    // declaração). Fica marcado e explicado na tela, e a pessoa confere antes de salvar.
    const regime = e.regime || d.regime, padrao = PADRAO_FORA[regime], era = PADRAO_FORA[d.regime];
    const trocaAliq = padrao && regime !== d.regime && (!era || (d.aliq_pis === era[0] && d.aliq_cofins === era[1]));
    S.empresaPendente = { ...d, nome: e.nome, email: d.email || e.email, fone: d.fone || e.fone,
      municipio: e.endereco ? e.endereco.municipio : d.municipio, cidade: e.endereco ? e.endereco.cidade : d.cidade,
      regime, ...(trocaAliq ? { aliq_pis: padrao[0], aliq_cofins: padrao[1] } : {}) };
    S.avisoRegime = e.regime_motivo || "";
    S.cnpjBuscado = soLetrasENumeros(d.documento);
    await desenha();
    recado(e.regime ? "Regime marcado: " + NOME_REGIME[e.regime] : "Dados preenchidos");
  };
  // Descoberta automática: com o CNPJ completo (digitado ou vindo do certificado), a busca roda sozinha, uma vez por CNPJ.
  const buscaSozinha = (v) => {
    const c = soLetrasENumeros(v);
    if (c.length === 14 && c !== S.cnpjBuscado) { S.cnpjBuscado = c; buscaCnpj(); }
  };
  const salvar = async (confirmar = false) => {
    try {
      const r = await api("salvar_empresa", { dados: d, confirmar_producao: confirmar });
      if (r.confirmar_producao) {
        abrirFolha("Passar para produção", [h("section", { class: "cartao" },
          h("p", {}, "Em produção as notas têm valor fiscal: geram imposto e só saem por cancelamento registrado no governo."),
          h("p", { class: "fraco" }, "Recomendado: antes, emitir uma nota no ambiente de teste e conferir o resultado."),
          h("div", { class: "botoes" }, botao("Passar para produção", () => { fecharFolha(); salvar(true); }, "principal"), botao("Continuar em teste", fecharFolha)))]);
        return;
      }
      await atualizaEstado(); recado("Dados salvos");
      if (S.estado.navegador && !S.estado.vinculo && window.ContaWeb) { await ligarConta(); return; }
      desenha();
    } catch (e) { erro.replaceChildren(aviso("erro", e.message)); erro.scrollIntoView({ block: "center" }); }
  };
  const tipoAviso = { ok: "certo", vence: "atencao", vencido: "erro", falta: "atencao" }[c.situacao];
  // Emissão sem certificado: o cliente dá procuração a uma empresa, e o serviço dela assina.
  const procuracao = est.modo === "procuracao", v = est.vinculo;
  const redesenha = async () => { await atualizaEstado(); S.empresaPendente = d; desenha(); };
  // Certificado recém-cadastrado trouxe o CNPJ: a busca dos dados e do regime começa sozinha.
  if (S.buscarCnpjAoAbrir) { S.buscarCnpjAoAbrir = false; setTimeout(() => buscaSozinha(d.documento), 0); }
  const trocaModo = async (modo) => { try { await api("definir_modo", { modo }); await redesenha(); } catch (e) { mostraErro(e); } };
  const abasModo = h("div", { class: "subabas", role: "tablist" },
    [["certificado", "Com meu certificado"], ["procuracao", "Sem certificado"]].map(([k, nome]) =>
      h("button", { type: "button", role: "tab", "aria-selected": String(est.modo === k), onclick: () => trocaModo(k) }, nome)));
  const quem = h("div", {}), testeVinculo = h("div", {});
  let codigo = "";
  // No navegador a pessoa já está dentro da conta do site: o código de ativação é pedido por ela, sem digitar nada.
  const ligarConta = async () => {
    try {
      await comEspera("Ligando a empresa à sua conta", async () => { const cod = await window.ContaWeb.codigo(); await api("vincular", { codigo: cod }); });
      recado("Empresa ligada à conta"); await redesenha();
    } catch (e) { mostraErro(e); }
  };
  if (procuracao && !v) {
    api("procuradora").then(
      (p) => quem.replaceChildren(aviso("neutro", "Empresa procuradora\n" + p.nome + "\nCNPJ " + p.documento),
        botao("Copiar o CNPJ da procuradora", () => { nativo("copiar", p.documento); recado("CNPJ copiado"); }), h("div", { style: "height:12px" })),
      (e) => quem.replaceChildren(aviso("erro", "Não foi possível falar com o serviço de emissão. " + e.message)));
  }
  const blocoVinculo = !procuracao ? null : v ? [
    aviso("certo", "Aparelho vinculado.\nAs notas de " + v.cnpj + " são assinadas por " + (v.procurador.nome || "a procuradora") + (v.procurador.documento ? " (CNPJ " + v.procurador.documento + ")." : ".")),
    h("p", { class: "fraco" }, "A procuração é sua: você pode cancelar quando quiser, no Portal de Serviços da Receita."),
    h("div", { class: "botoes" },
      botao("Testar a conexão", async () => {
        try { const r = await comEspera("Testando a conexão com o serviço e com o governo", () => api("testar_conexao")); testeVinculo.replaceChildren(aviso("certo", r.texto)); }
        catch (e) { testeVinculo.replaceChildren(aviso("erro", "O teste não passou. " + e.message)); }
      }),
      botao("Desvincular este aparelho", async () => { try { await api("desvincular"); recado("Aparelho desvinculado"); await redesenha(); } catch (e) { mostraErro(e); } }, "perigo")),
    testeVinculo,
  ] : [
    h("p", { class: "fraco" }, "Para quem não tem certificado digital. Você autoriza uma vez, com a conta gov.br da empresa, e as notas passam a ser assinadas pela empresa procuradora."),
    quem,
    h("ol", { class: "passos" },
      h("li", {}, "Abra o Portal de Serviços da Receita e entre com a conta gov.br."),
      h("li", {}, "Em Nova Autorização, informe o CNPJ da procuradora e o prazo de validade."),
      h("li", {}, "Marque o serviço da NFS-e, confirme e assine."),
      h("li", {}, est.navegador ? "Volte aqui e salve os dados da empresa: a ligação com a sua conta é feita na hora." : "Volte aqui, com os dados da empresa já salvos, e digite o código de ativação.")),
    botao("Abrir o Portal de Serviços da Receita", () => abrirLink("https://servicos.receitafederal.gov.br/")),
    h("div", { style: "height:12px" }),
    est.demonstracao ? aviso("atencao", "Na demonstração o vínculo é simulado. Use o código DEMONSTRA.") : null,
    est.navegador ? null : campo("Código de ativação", entrada("", (x) => { codigo = x; }, { placeholder: "XXXXX-XXXXX", autocapitalize: "characters", autocomplete: "off" })),
    est.navegador ? (est.empresa ? botao("Ligar à minha conta", ligarConta, "principal") : h("p", { class: "fraco" }, "Salve os dados da empresa abaixo para ligar à sua conta."))
      : botao("Vincular", async () => {
        try { await comEspera("Vinculando o aparelho", () => api("vincular", { codigo })); recado("Aparelho vinculado"); await redesenha(); }
        catch (e) { mostraErro(e); }
      }, "principal"),
  ];
  return [
    h("h1", {}, "Minha empresa"),
    h("p", { class: "fraco" }, "Preenchidos uma vez, valem para todas as notas."),
    avisoDemonstracao(),
    h("section", { class: "cartao" },
      h("h2", {}, est.servidor ? "Como a nota é assinada" : "Certificado digital"),
      est.servidor && !est.navegador ? abasModo : null,
      blocoVinculo,
      procuracao ? null : h("div", {},
      aviso(tipoAviso, c.tem ? c.titular + "\n" + c.tipo + " " + c.documento + "\nVálido até " + c.valido_ate + "." + (c.texto ? "\n" + c.texto : "") : c.texto + " Sem ele o governo não aceita a nota."),
      c.tem ? null : h("p", { class: "fraco" }, "É o arquivo .pfx ou .p12 do e-CNPJ (para MEI serve o e-CPF do titular). Ele e a senha ficam guardados só neste aparelho, protegidos pelo cofre do próprio aparelho."),
      h("div", { class: "botoes" },
        est.demonstracao && !c.tem ? botao("Usar certificado de demonstração", async () => {
          try { await comEspera("Criando o certificado de demonstração", () => api("certificado_demonstracao")); await atualizaEstado(); recado("Certificado de demonstração criado"); desenha(); }
          catch (e) { mostraErro(e); }
        }, "principal") : null,
        botao(c.tem ? "Trocar certificado" : "Cadastrar certificado", cadastrarCertificado, c.tem || est.demonstracao ? "" : "principal"),
        c.tem ? botao("Testar a conexão com o governo", async () => {
          try { const r = await comEspera("Testando a conexão com o governo", () => api("testar_conexao")); teste.replaceChildren(aviso("certo", r.texto)); }
          catch (e) { teste.replaceChildren(aviso("erro", "O teste não passou. " + e.message)); }
        }) : null),
      teste)),
    h("section", { class: "cartao" },
      h("h2", {}, "Dados da empresa"),
      campo("CNPJ", entradaDocumento(d.documento, (v) => { d.documento = v; buscaSozinha(v); }, true)),
      botao("Buscar dados do CNPJ", buscaCnpj), situacao,
      campo("Nome ou razão social", entrada(d.nome, (v) => { d.nome = v; })),
      campo("Regime", h("select", { id: "regime", onchange: (e) => { const antes = d.regime; d.regime = e.target.value; blocoSimples.hidden = d.regime !== "SIMPLES"; blocoPresumido.hidden = !foraDoSimples(); aoTrocarRegime(antes); if (d.regime === "SIMPLES") simula(); } },
        h("option", { value: "MEI", selected: d.regime === "MEI" }, "MEI (Microempreendedor Individual)"),
        h("option", { value: "SIMPLES", selected: d.regime === "SIMPLES" }, "Simples Nacional (ME ou EPP)"),
        h("option", { value: "NORMAL", selected: d.regime === "NORMAL" }, "Lucro Presumido (fora do Simples)"),
        h("option", { value: "REAL", selected: d.regime === "REAL" }, "Lucro Real (fora do Simples)"))),
      campoCidade("Cidade do cadastro do CNPJ", d.municipio, d.cidade, (cod, nome) => { d.municipio = cod; d.cidade = nome; }),
      campo("Inscrição municipal (se tiver)", entrada(d.inscricao_municipal, (v) => { d.inscricao_municipal = v; })),
      h("div", { class: "linha" },
        campo("Telefone (opcional)", entrada(d.fone, (v) => { d.fone = v; }, { type: "tel", inputmode: "tel" })),
        campo("E-mail (opcional)", entrada(d.email, (v) => { d.email = v; }, { type: "email", inputmode: "email" })))),
    blocoSimples,
    blocoPresumido,
    h("section", { class: "cartao" },
      h("h2", {}, "Ambiente e numeração"),
      campo("Onde as notas são emitidas", h("select", { onchange: (e) => { d.ambiente = e.target.value; } },
        h("option", { value: "2", selected: d.ambiente === "2" }, "Teste (notas sem valor fiscal)"),
        h("option", { value: "1", selected: d.ambiente === "1" }, "Produção (notas de verdade)"))),
      h("div", { class: "linha" },
        campo("Série", entrada(d.serie, (v) => { d.serie = v; }, { inputmode: "numeric" })),
        campo("Começar a numeração em", entrada(d.numero_inicial, (v) => { d.numero_inicial = v; }, { inputmode: "numeric" }))),
      h("p", { class: "fraco" }, "Use outra série se já emite por outro programa, para os números não colidirem."),
      elo(S.tecnico ? "Esconder opções técnicas" : "Mostrar opções técnicas", () => { S.tecnico = !S.tecnico; S.empresaPendente = d; desenha(); }),
      S.tecnico ? h("div", {},
        campo("Algoritmo da assinatura", h("select", { onchange: (e) => { d.assinatura = e.target.value; } },
          h("option", { value: "sha256", selected: d.assinatura === "sha256" }, "SHA-256 (padrão)"),
          h("option", { value: "sha1", selected: d.assinatura === "sha1" }, "SHA-1 (só se o governo recusar a assinatura)"))),
        h("label", { class: "marcar" }, h("input", { type: "checkbox", checked: d.leiaute_r4, onchange: (e) => { d.leiaute_r4 = e.target.checked; } }),
          "Enviar os campos novos do Simples Nacional (Release 4 da Nota Técnica 009)"),
        campo("Endereço do serviço de emissão sem certificado", entrada(est.servidor, (x) => { d.servidor = x; }, { inputmode: "url", placeholder: "https://" })),
        botao("Gravar o endereço do serviço", async () => {
          try { await api("definir_modo", { modo: est.modo, servidor: d.servidor === undefined ? est.servidor : d.servidor }); recado("Endereço gravado"); await redesenha(); }
          catch (e) { mostraErro(e); }
        }),
        h("div", { style: "height:8px" }),
        botao("Verificar o aplicativo", verificarAplicativo)) : null),
    erro,
    botao("Salvar", () => salvar(false), "principal"),
    h("p", { class: "fraco", style: "margin-top:16px;text-align:center" }, est.nome_programa + " " + est.versao),
    est.demonstracao || est.navegador ? null : h("div", { style: "text-align:center" }, elo("Procurar versão nova", procurarAtualizacao)),
    est.navegador && window.ContaWeb ? h("p", { class: "fraco", style: "text-align:center" }, "Conta de " + window.ContaWeb.usuario + ". ", elo("Abrir o painel da conta", () => { window.location.href = "/painel/"; })) : null,
  ];
}

async function verificarAplicativo() {
  try {
    const r = await comEspera("Verificando o aplicativo", () => api("autoteste"));
    abrirFolha("Verificação do aplicativo", [h("section", { class: "cartao" },
      aviso(r.tudo_certo ? "certo" : "erro", r.tudo_certo ? "Tudo o que a emissão precisa está funcionando neste aparelho." : "Há item com falha. Envie esta tela ao suporte."),
      h("dl", { class: "dados" }, r.itens.map((i) => h("div", {}, h("dt", {}, i.item), h("dd", { class: i.ok === false ? "sit-rejeitada" : i.ok ? "sit-autorizada" : "" }, (i.ok === false ? "Falhou: " : i.ok ? "Certo: " : "") + i.detalhe)))),
      h("p", { class: "fraco" }, "Nada é enviado ao governo nesta verificação."),
      botao("Fechar", fecharFolha, "principal"))]);
  } catch (e) { mostraErro(e); }
}

async function cadastrarCertificado() {
  let arq;
  try { arq = await escolherArquivo(); } catch (e) { return mostraErro(e); }
  if (!arq) return;
  let senha = "";
  const erro = h("div", {});
  const usar = async () => {
    try {
      const r = await comEspera("Conferindo o certificado", () => api("guardar_certificado", { arquivo_b64: arq.b64, senha }));
      fecharFolha();
      if (!S.estado.empresa && r.sugestao_cnpj) { S.empresaPendente = { documento: r.sugestao_cnpj, nome: r.sugestao_nome }; S.buscarCnpjAoAbrir = true; }
      await atualizaEstado(); recado("Certificado cadastrado"); desenha();
    } catch (e) { erro.replaceChildren(aviso("erro", e.message)); }
  };
  const campoSenha = h("input", { type: "password", autocomplete: "off", oninput: (e) => { senha = e.target.value; } });
  campoSenha.addEventListener("keydown", (e) => { if (e.key === "Enter") usar(); });
  abrirFolha("Certificado digital", [h("section", { class: "cartao" },
    h("p", {}, "Arquivo escolhido: " + arq.nome),
    campo("Senha do certificado", campoSenha), erro,
    botao("Usar este certificado", usar, "principal"))]);
  campoSenha.focus();
}

// --- início ---------------------------------------------------------------------------------------------
for (const b of document.querySelectorAll("#abas button")) b.addEventListener("click", () => { fecharFolha(); if (b.dataset.aba === "nota" && S.resultado) S.resultado = null; ir(b.dataset.aba); });
(async function inicio() {
  try {
    await atualizaEstado();
    S.form = formVazio();
    if (window.ContaWeb && !S.estado.empresa) { S.empresaPendente = { documento: window.ContaWeb.cnpj, nome: window.ContaWeb.nome }; S.buscarCnpjAoAbrir = true; }
    ir(S.estado.empresa ? "nota" : "empresa");
    // Sem esperar por isso para abrir: a consulta ao site roda por trás e, se houver versão nova, o aviso aparece.
    api("atualizacao").then((a) => { if (a && a.tem) { S.atualizacao = a; if (!$("#folha") || $("#folha").hidden !== false) desenha(); } }).catch(() => {});
  } catch (e) { $("#pagina").replaceChildren(aviso("erro", "O aplicativo não conseguiu abrir os dados. " + e.message)); }
})();
