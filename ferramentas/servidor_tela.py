"""Serve a tela do aplicativo no navegador do computador, para conferência.

Uso: python ferramentas/servidor_tela.py [porta] [--exemplo | --exemplo-simples | --vazio]

A tela é a mesma do celular (android/app/src/main/assets/tela) e fala com a
mesma ponte. Os dados ficam numa pasta temporária, nunca na do usuário. Com
--exemplo o governo é simulado (o dos testes): nenhuma nota sai de verdade.
Só atende conexões deste computador (127.0.0.1).
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import tempfile
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

RAIZ = Path(__file__).resolve().parent.parent
TELA = RAIZ / "android" / "app" / "src" / "main" / "assets" / "tela"
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))


def prepara(modo: str) -> Path:
    dados = Path(tempfile.mkdtemp(prefix="nd_tela_"))
    os.environ["NOTADIRETA_DADOS"] = str(dados)
    from notadireta import banco as B, consultas, dps as D, emissao as E, ponte, sefin as S

    consultas.INTERNET = False
    if modo == "vazio":
        ponte.iniciar(emissor=E.Emissor(B.Banco()))
        return dados
    import conftest as C
    from notadireta.certificado import guardar

    cert = guardar(C.cria_pfx(nome="SALAO BELA VISTA LTDA"), C.SENHA_TESTE)
    banco = B.Banco()
    regime = D.SIMPLES if modo == "simples" else D.MEI
    banco.gravar_emitente(D.Emitente(documento="11.222.333/0001-81", nome="Salão Bela Vista Ltda", regime=regime, municipio="4314902"))
    if regime == D.SIMPLES:
        banco.gravar("rbt12", Decimal("500000"))
    banco.salvar_servico({"apelido": "Corte de cabelo", "codigo": "060101", "descricao": "Corte de cabelo masculino", "valor": "60.00", "nbs": "126021000", "ind_op": "030101"})
    banco.salvar_servico({"apelido": "Manutenção de computador", "codigo": "140101", "descricao": "Manutenção e limpeza de computador", "valor": "180.00"})
    governo = C.GovernoSimulado()
    emissor = E.Emissor(banco, cert, S.Cliente(cert, S.HOMOLOGACAO, transporte=governo))
    for nome, doc, valor, falha in (
        ("Maria Aparecida Souza", "529.982.247-25", "60.00", None), ("", "", "45.00", None),
        ("Padaria Pão Quente Ltda", "11.444.777/0001-61", "350.00", None), ("", "", "80.00", "rejeita"), ("", "", "120.00", "cai_antes"),
    ):
        n = emissor.nova_nota()
        n.servico = D.Servico(codigo="060101", descricao="Corte de cabelo e escova")
        n.valor = Decimal(valor)
        if doc:
            ender = D.Endereco("90010000", "Rua dos Andradas", "100", "", "Centro Histórico", "4314902") if len(doc) > 14 else D.Endereco()
            n.tomador = D.Tomador(documento=doc, nome=nome, endereco=ender)
        governo.falha = falha
        emissor.emitir(n)
    prepara.governo = governo
    ponte.iniciar(emissor=emissor)
    return dados


class Atende(BaseHTTPRequestHandler):
    pasta_dados: Path = Path(".")

    def log_message(self, *a):  # silêncio no terminal
        pass

    def _envia(self, status: int, corpo: bytes, tipo: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def do_POST(self):
        from notadireta import ponte

        partes = urlsplit(self.path)
        if not partes.path.startswith("/api/"):
            return self._envia(404, b"{}", "application/json")
        corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}"
        if partes.path == "/api/__falha":  # só nesta ferramenta: programa a próxima resposta do governo simulado
            prepara.governo.falha = json.loads(corpo).get("falha")
            return self._envia(200, b'{"ok": true, "dado": null}', "application/json")
        if partes.path in ("/api/__versao", "/api/__cnpj"):
            # Só nesta ferramenta: o que o site "publica" como versão mais recente e o que o
            # cadastro público "responde" para um CNPJ, sem depender de internet.
            from notadireta import consultas, marca

            respostas = prepara.__dict__.setdefault("respostas", {})
            respostas[marca.ENDERECO_VERSAO if partes.path == "/api/__versao" else "/api/cnpj/v1/"] = json.loads(corpo)
            consultas.INTERNET = True
            consultas._json = lambda url: next((dado for trecho, dado in respostas.items() if trecho in url), None)
            return self._envia(200, b'{"ok": true, "dado": null}', "application/json")
        resposta = ponte.chamar(partes.path[5:], corpo)
        self._envia(200, resposta.encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        partes = urlsplit(self.path)
        if partes.path == "/arquivo":
            alvo = Path(parse_qs(partes.query).get("caminho", [""])[0]).resolve()
            if self.pasta_dados.resolve() not in alvo.parents or not alvo.is_file():
                return self._envia(404, b"nao encontrado", "text/plain")
            return self._envia(200, alvo.read_bytes(), mimetypes.guess_type(alvo.name)[0] or "application/octet-stream")
        nome = partes.path.lstrip("/") or "index.html"
        alvo = (TELA / nome).resolve()
        if TELA.resolve() not in alvo.parents or not alvo.is_file():
            return self._envia(404, b"nao encontrado", "text/plain")
        self._envia(200, alvo.read_bytes(), (mimetypes.guess_type(alvo.name)[0] or "text/plain") + "; charset=utf-8")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    porta = int(args[0]) if args else 8765
    modo = "simples" if "--exemplo-simples" in sys.argv else ("vazio" if "--vazio" in sys.argv else "exemplo")
    Atende.pasta_dados = prepara(modo)
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Atende)
    print(f"Tela em http://127.0.0.1:{porta}/  (modo {modo}; dados em {Atende.pasta_dados})", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
