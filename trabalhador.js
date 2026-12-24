// Web Worker: carrega o Python (Pyodide) e o núcleo do programa, e atende a tela.
// Tudo roda no navegador de quem abriu a página; nada é enviado a servidor nosso.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const { loadPyodide } = await import(PYODIDE + "pyodide.mjs");  // worker do tipo módulo

const pronto = (async () => {
  const py = await loadPyodide({ indexURL: PYODIDE });
  postMessage({ tipo: "andamento", texto: "Carregando as bibliotecas" });
  await py.loadPackage(["cryptography", "micropip"]);
  const zip = await (await fetch("nucleo.zip?v=914d967f96")).arrayBuffer();
  py.unpackArchive(zip, "zip", { extractDir: "/nucleo" });
  await py.runPythonAsync(`
import sys
sys.path.insert(0, "/nucleo")
import micropip
await micropip.install(["reportlab==4.2.5", "chardet", "xmlschema==3.4.3", "elementpath==4.6.0"], deps=False)
import inicio_web
inicio_web.iniciar()
from notadireta import ponte
`);
  return py;
})();
pronto.then(() => postMessage({ tipo: "pronto" }), (e) => postMessage({ tipo: "falha", texto: String(e) }));

onmessage = async (evento) => {
  const { id, acao, metodo, argumentos, caminho } = evento.data;
  try {
    const py = await pronto;
    if (acao === "chamar") {
      const chamar = py.globals.get("ponte").chamar;
      postMessage({ tipo: "resposta", id, texto: chamar(metodo, argumentos) });
    } else if (acao === "arquivo") {
      const dados = py.FS.readFile(caminho);
      postMessage({ tipo: "arquivo", id, dados }, [dados.buffer]);
    }
  } catch (e) {
    postMessage({ tipo: "resposta", id, texto: JSON.stringify({ ok: false, erro: "A demonstração encontrou um erro.", detalhe: String(e) }) });
  }
};
