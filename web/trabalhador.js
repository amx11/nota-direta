// Web Worker: carrega o Python (Pyodide) e o núcleo do programa, e atende a tela.
// Dois modos, escolhidos pela página (web.js) na primeira mensagem:
// - demonstração: tudo roda no navegador, o governo é simulado e nada fica guardado;
// - conta (iPhone e computador): notas de verdade pelo serviço de emissão do site; os dados ficam
//   guardados neste navegador (IndexedDB), numa pasta por empresa;
// - ios: dentro do aplicativo de iPhone, que faz a conexão com o governo e guarda o certificado
//   (web/inicio_ios.py); os dados ficam guardados no aplicativo.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

// A escuta vem antes de qualquer espera. Num worker do tipo módulo, a mensagem que chega enquanto
// o arquivo ainda está parado num "await" de cima se perde se não houver quem a receba: a página
// manda o modo logo ao abrir, e sem isto o programa ficava esperando para sempre.
let recebeInicio;
const inicio = new Promise((resolve) => { recebeInicio = resolve; });
onmessage = (evento) => { if (evento.data.acao === "iniciar") recebeInicio(evento.data); else atender(evento.data); };

postMessage({ tipo: "andamento", texto: "Carregando o Python" });
const { loadPyodide } = await import(PYODIDE + "pyodide.mjs");  // worker do tipo módulo
let modo = "demonstracao";
// Grava no armazenamento do navegador o que o programa escreveu na pasta de dados.
let gravar = async () => {};
// Operações que só leem: não precisam esperar a gravação.
const SO_LEITURA = new Set(["estado", "notas", "nota", "clientes", "servicos", "buscar_municipios", "buscar_servicos", "detalhes_servico",
  "buscar_cep", "buscar_cnpj", "conferir", "simular_simples", "procuradora", "atualizacao", "autoteste"]);

const pronto = (async () => {
  const cfg = await inicio;
  modo = cfg.modo;
  const py = await loadPyodide({ indexURL: PYODIDE });
  postMessage({ tipo: "andamento", texto: "Carregando as bibliotecas" });
  await py.loadPackage(["cryptography", "micropip"]);
  const zip = await (await fetch("nucleo.zip")).arrayBuffer();
  py.unpackArchive(zip, "zip", { extractDir: "/nucleo" });
  if (modo !== "demonstracao") {
    postMessage({ tipo: "andamento", texto: "Abrindo os seus dados" });
    py.FS.mkdirTree(cfg.pasta);
    py.FS.mount(py.FS.filesystems.IDBFS, {}, cfg.pasta);
    const sincroniza = (ler) => new Promise((resolve, reject) => py.FS.syncfs(ler, (e) => (e ? reject(e) : resolve())));
    postMessage({ tipo: "andamento", texto: "Lendo os dados guardados" });
    await sincroniza(true);
    gravar = () => sincroniza(false);
    py.globals.set("ENDERECO_DO_SERVICO", cfg.api);
    py.globals.set("PASTA_DOS_DADOS", cfg.pasta);
  }
  postMessage({ tipo: "andamento", texto: "Instalando os componentes" });
  await py.runPythonAsync(`
import sys
sys.path.insert(0, "/nucleo")
import micropip
await micropip.install(["reportlab==4.2.5", "chardet", "xmlschema==3.4.3", "elementpath==4.6.0"], deps=False)
`);
  postMessage({ tipo: "andamento", texto: "Ligando o programa" });
  await py.runPythonAsync((modo === "ios" ? `
import inicio_ios
inicio_ios.iniciar(PASTA_DOS_DADOS)
` : modo === "conta" ? `
import inicio_conta
inicio_conta.iniciar(ENDERECO_DO_SERVICO, PASTA_DOS_DADOS)
` : `
import inicio_web
inicio_web.iniciar()
`) + `
from notadireta import ponte
`);
  postMessage({ tipo: "andamento", texto: "Guardando os dados" });
  await gravar();
  return py;
})();
pronto.then(() => postMessage({ tipo: "pronto" }), (e) => postMessage({ tipo: "falha", texto: String(e) }));

async function atender({ id, acao, metodo, argumentos, caminho }) {
  try {
    const py = await pronto;
    if (acao === "chamar") {
      const chamar = py.globals.get("ponte").chamar;
      const texto = chamar(metodo, argumentos);
      // O que mudou só é dado como feito depois de gravado no navegador: fechar a página logo em seguida não perde a nota.
      if (!SO_LEITURA.has(metodo)) await gravar();
      postMessage({ tipo: "resposta", id, texto });
    } else if (acao === "arquivo") {
      const dados = py.FS.readFile(caminho);
      postMessage({ tipo: "arquivo", id, dados }, [dados.buffer]);
    }
  } catch (e) {
    postMessage({ tipo: "resposta", id, texto: JSON.stringify({ ok: false, erro: modo === "demonstracao" ? "A demonstração encontrou um erro." : "O programa encontrou um erro.", detalhe: String(e) }) });
  }
}
