"""Demonstração no navegador: liga o núcleo a um governo simulado.

Roda dentro do Pyodide (Python no navegador). De uma página da web não há
como apresentar o certificado digital ao servidor do governo, então aqui a
emissão é SIMULADA: a nota não vai a lugar nenhum e nada fica guardado depois
que a página fecha. A tela avisa isso em todos os resultados.
"""
from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import os

from notadireta import banco as B, certificado, consultas, emissao, ponte, sefin, tabelas, xmlu
from notadireta.dps import NS


class GovernoDeDemonstracao:
    """Responde como a Sefin Nacional, na memória da página. Nada sai do navegador."""

    def __init__(self, banco: B.Banco):
        self.banco = banco
        self.notas: dict[str, tuple[str, bytes]] = {}

    @staticmethod
    def _resp(status: int, dado: dict) -> sefin.Resposta:
        return sefin.Resposta(status, json.dumps(dado).encode("utf-8"))

    def _gera(self, xml_dps: bytes) -> tuple[str, bytes]:
        dps = xmlu.analisa(xml_dps)
        inf = dps.find(f"{{{NS}}}infDPS")
        t = lambda c: (inf.findtext("/".join(f"{{{NS}}}{p}" for p in c.split("/"))) or "")  # noqa: E731
        ident = inf.get("Id")
        numero = len(self.notas) + 1
        chave = (ident[3:10] + "2" + ident[10:25] + f"{numero:013d}" + dt.date.today().strftime("%y%m") + ident[25:30] + "DEMO" + "0")[:50]
        nota = xmlu.E(NS, "NFSe", versao="1.02")
        i = xmlu.sub(nota, NS, "infNFSe", Id="NFS" + chave)
        mun_emit, mun_prest = tabelas.municipio(t("cLocEmi")), tabelas.municipio(t("serv/locPrest/cLocPrestacao"))
        servico = tabelas.servico(t("serv/cServ/cTribNac"))
        em = self.banco.emitente()
        campos = [
            ("xLocEmi", mun_emit[1] if mun_emit else "-"), ("xLocPrestacao", mun_prest[1] if mun_prest else "-"),
            ("nNFSe", str(numero)), ("cLocIncid", t("serv/locPrest/cLocPrestacao")), ("xLocIncid", mun_prest[1] if mun_prest else "-"),
            ("xTribNac", servico[1] if servico else "-"), ("verAplic", "Demonstracao"), ("ambGer", "2"), ("tpEmis", "1"),
            ("procEmi", "1"), ("cStat", "107" if t("prest/regTrib/opSimpNac") == "2" else "100"),
            ("dhProc", dt.datetime.now().astimezone().replace(microsecond=0).isoformat()), ("nDFSe", str(numero)),
        ]
        for nome, valor in campos:
            xmlu.sub(i, NS, nome, valor)
        emit = xmlu.sub(i, NS, "emit")
        xmlu.sub(emit, NS, "CNPJ", t("prest/CNPJ"))
        xmlu.sub(emit, NS, "xNome", em.nome if em else "-")
        xmlu.sub(xmlu.sub(i, NS, "valores"), NS, "vLiq", t("valores/vServPrest/vServ"))
        xmlu.sub(i, NS, "xOutInf", "DEMONSTRAÇÃO: esta nota não foi enviada ao governo e não tem valor fiscal.")
        i.append(dps)
        return chave, xmlu.documento(nota)

    def __call__(self, metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> sefin.Resposta:
        caminho = url.split("nfse.gov.br", 1)[-1]
        dado = json.loads(corpo) if corpo else {}
        if metodo == "POST" and caminho.endswith("/nfse"):
            xml = gzip.decompress(base64.b64decode(dado["dpsXmlGZipB64"]))
            ident = xmlu.analisa(xml).find(f"{{{NS}}}infDPS").get("Id")
            if ident not in self.notas:
                self.notas[ident] = self._gera(xml)
            chave, nfse = self.notas[ident]
            return self._resp(201, {"tipoAmbiente": 2, "idDps": ident, "chaveAcesso": chave, "nfseXmlGZipB64": sefin.compacta(nfse), "alertas": []})
        if metodo == "GET" and "/dps/" in caminho:
            ident = caminho.rsplit("/", 1)[-1]
            if ident in self.notas:
                return self._resp(200, {"idDps": ident, "chaveAcesso": self.notas[ident][0]})
            return self._resp(404, {})
        if metodo == "POST" and caminho.endswith("/eventos"):
            return self._resp(201, {"eventoXmlGZipB64": sefin.compacta(b"<evento/>")})
        if metodo == "GET" and "/nfse/" in caminho:
            chave = caminho.rsplit("/", 1)[-1]
            for c, xml in self.notas.values():
                if c == chave:
                    return self._resp(200, {"chaveAcesso": c, "nfseXmlGZipB64": sefin.compacta(xml)})
            return self._resp(404, {})
        if metodo == "GET" and caminho.endswith("/convenio"):
            return self._resp(200, {"parametrosConvenio": {"aderenteEmissorNacional": 1}})
        return self._resp(404, {})


def _json_pelo_navegador(url: str) -> dict | None:
    """CEP e CNPJ: a consulta sai pelo próprio navegador (pedido síncrono, permitido dentro do worker)."""
    try:
        from js import XMLHttpRequest

        pedido = XMLHttpRequest.new()
        pedido.open("GET", url, False)
        pedido.send(None)
        if pedido.status != 200:
            return None
        dado = json.loads(str(pedido.responseText))
    except Exception:  # sem resposta: a tela pede para preencher à mão
        return None
    return dado if isinstance(dado, dict) else None


def iniciar() -> None:
    os.makedirs("/dados", exist_ok=True)
    os.environ["NOTADIRETA_DADOS"] = "/dados"
    # Não há cofre no navegador; o certificado fica só na memória desta página.
    certificado.usar_cofre(lambda d: d, lambda d: d)
    consultas._json = _json_pelo_navegador
    banco = B.Banco()
    governo = GovernoDeDemonstracao(banco)
    banco.gravar("servidor_procuracao", "https://demonstracao.invalid")
    ponte.iniciar(emissor=emissao.Emissor(banco, transporte=governo, transporte_remoto=_procuracao_de_demonstracao(governo)), demonstracao=True)
    _exemplo(banco)


def _procuracao_de_demonstracao(governo):
    """O serviço de procuração de verdade (notadireta/servidor), rodando dentro da página,
    com uma procuradora de mentira. Qualquer empresa se vincula com o código DEMONSTRA."""
    estado = {}

    def leva(metodo, url, corpo, cabecalhos):
        from notadireta import remoto
        from notadireta.certificado import carregar_pfx
        from notadireta.servidor.guarda import Guarda, GuardaErro
        from notadireta.servidor.servico import Servico

        if "servico" not in estado:   # criado no primeiro uso: gerar a chave da procuradora leva alguns segundos
            cert = carregar_pfx(ponte.pfx_de_demonstracao("11444777000161", "PROCURADORA DE DEMONSTRACAO"), "demonstracao")
            estado["servico"] = Servico(Guarda(), cert, transporte=governo)
            estado["direto"] = remoto.transporte_local(estado["servico"])
        if url.endswith("/v1/ativar"):
            guarda = estado["servico"].guarda
            try:
                cnpj = str(json.loads(corpo or b"{}").get("cnpj") or "")
                if not guarda.conta(cnpj):
                    guarda.nova_conta(cnpj, "Empresa da demonstração")
                guarda.novo_codigo(cnpj, codigo="DEMONSTRA")
            except (GuardaErro, ValueError):
                pass   # CNPJ inválido: o serviço responde que o código não confere
        return estado["direto"](metodo, url, corpo, cabecalhos)

    return leva


def _exemplo(banco: B.Banco) -> None:
    """A demonstração já abre pronta para emitir: empresa, certificado e serviços de exemplo,
    com nomes que dizem que são de exemplo. Quem quiser troca tudo em Empresa."""
    from notadireta import dps

    banco.gravar_emitente(dps.Emitente(documento="11.222.333/0001-81", nome="Empresa de Exemplo (demonstração)", regime=dps.MEI, municipio="3550308"))
    ponte.chamar("certificado_demonstracao")
    for apelido, codigo, descricao, valor in (
        ("Corte de cabelo", "060101", "Corte de cabelo", "60.00"),
        ("Manutenção de computador", "140101", "Manutenção e limpeza de computador", "180.00"),
        ("Aula particular", "080201", "Aula particular", "100.00"),
    ):
        ponte.chamar("salvar_servico", json.dumps({"servico": {"apelido": apelido, "codigo": codigo, "descricao": descricao, "valor": valor}}))
