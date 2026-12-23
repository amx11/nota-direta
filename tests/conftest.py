"""Apoio dos testes: pasta de dados isolada, certificado de teste e governo simulado."""
from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

# Nota real usada como referência independente da assinatura. Não fica neste
# repositório (traz dados de terceiros): é baixada do projeto aberto de onde
# veio, numa revisão fixa, e conferida pelo resumo SHA-256.
AMOSTRA = Path(__file__).resolve().parent / "amostras" / "nfse_real_v101.xml"
AMOSTRA_URL = ("https://raw.githubusercontent.com/Fm-s/open-nfse/5376ae36e5777cdd5ed71c259ab35e41d32ff38f/"
               "specs/samples/21113002200574753000100000000000146726037032711025.xml")
AMOSTRA_SHA256 = "a62bb328e4a765e82707446d44764695527a07d418d1f1274359cd0a14542a0f"


def amostra_real() -> Path:
    """Caminho da nota real de exemplo; baixa na primeira vez. Falha com clareza se não conseguir."""
    import hashlib
    import urllib.request

    if not AMOSTRA.exists():
        AMOSTRA.parent.mkdir(exist_ok=True)
        try:
            with urllib.request.urlopen(AMOSTRA_URL, timeout=30) as r:
                AMOSTRA.write_bytes(r.read())
        except OSError as e:
            raise RuntimeError(f"Não foi possível baixar a nota de exemplo dos testes ({AMOSTRA_URL}): {e}") from e
    if hashlib.sha256(AMOSTRA.read_bytes()).hexdigest() != AMOSTRA_SHA256:
        raise RuntimeError(f"A nota de exemplo em {AMOSTRA} não é a esperada (resumo diferente). Apague o arquivo e rode de novo.")
    return AMOSTRA


def dados_da_amostra() -> dict:
    """Valores lidos da nota real pela lxml, para os testes compararem sem repetir dados de terceiros no código."""
    ns = "{http://www.sped.fazenda.gov.br/nfse}"
    raiz = etree.parse(str(amostra_real())).getroot()
    inf = raiz.find(f"{ns}infNFSe")
    dps = inf.find(f"{ns}DPS/{ns}infDPS")
    return {
        "chave": inf.get("Id")[3:],
        "id_dps": dps.get("Id"),
        "emit_cnpj": inf.findtext(f"{ns}emit/{ns}CNPJ"),
        "emit_nome": inf.findtext(f"{ns}emit/{ns}xNome"),
        "toma_doc": dps.findtext(f"{ns}toma/{ns}CPF"),
        "toma_nome": dps.findtext(f"{ns}toma/{ns}xNome"),
    }


CNPJ_TESTE = "11222333000181"
CPF_TESTE = "52998224725"
SENHA_TESTE = "senha-de-teste"


@pytest.fixture(autouse=True)
def _dados_isolados(tmp_path, monkeypatch):
    """Nenhum teste lê ou grava a pasta de dados real do usuário."""
    monkeypatch.setenv("NOTADIRETA_DADOS", str(tmp_path / "dados"))
    yield


def _der_texto(texto: str) -> bytes:
    """OCTET STRING, como as autoridades da ICP-Brasil gravam o otherName."""
    corpo = texto.encode("ascii")
    return bytes([0x04, len(corpo)]) + corpo


def cria_pfx(cnpj: str | None = CNPJ_TESTE, cpf: str | None = None, dias: int = 365, nome: str = "EMPRESA DE TESTE LTDA") -> bytes:
    """Certificado autoassinado com os campos de identificação da ICP-Brasil."""
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    doc = cnpj or cpf
    sujeito = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{nome}:{doc}")])
    outros = []
    if cnpj:
        outros.append(x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.3"), _der_texto(cnpj)))
        outros.append(x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.4"), _der_texto("01011980" + CPF_TESTE + "0" * 11)))
    else:
        outros.append(x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.1"), _der_texto("01011980" + cpf + "0" * 11)))
    agora = dt.datetime.now(dt.timezone.utc)
    inicio = agora - dt.timedelta(days=1) if dias > 0 else agora - dt.timedelta(days=400)
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujeito).issuer_name(sujeito).public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(inicio).not_valid_after(agora + dt.timedelta(days=dias))
        .add_extension(x509.SubjectAlternativeName(outros), critical=False)
        .sign(chave, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        b"teste", chave, cert, None, serialization.BestAvailableEncryption(SENHA_TESTE.encode()),
    )


@pytest.fixture(scope="session")
def pfx_bytes() -> bytes:
    return cria_pfx()


@pytest.fixture(scope="session")
def cert(pfx_bytes):
    from notadireta.certificado import carregar_pfx

    return carregar_pfx(pfx_bytes, SENHA_TESTE)


def nota_mei():
    from notadireta import dps as D, tabelas as T

    n = D.Nota()
    n.emitente = D.Emitente(documento=CNPJ_TESTE, nome="Fulano de Tal MEI", regime=D.MEI, municipio="4314902")
    n.servico = D.Servico(codigo="060101", descricao="Corte de cabelo", nbs=T.nbs_do_servico("060101")[0][0])
    n.trib.ind_op = "030101"
    n.valor = Decimal("50.00")
    n.numero = 1
    n.competencia = dt.date(2026, 12, 20)
    n.emissao = dt.datetime(2026, 12, 21, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
    return n


def nota_simples():
    from notadireta import dps as D, tabelas as T

    n = D.Nota()
    n.emitente = D.Emitente(documento=CNPJ_TESTE, nome="Empresa de Teste Ltda", regime=D.SIMPLES, municipio="4314902",
                            inscricao_municipal="123456", email="contato@exemplo.com.br", fone="(51) 3333-4444")
    n.tomador = D.Tomador(
        documento="11.444.777/0001-61", nome="Cliente de Teste S.A.", email="financeiro@cliente.com.br",
        endereco=D.Endereco("90010-000", "Rua dos Andradas", "100", "Sala 2", "Centro Histórico", "4314902"),
    )
    n.servico = D.Servico(codigo="010101", descricao="Desenvolvimento de sistema sob encomenda\nEtapa 1", nbs=T.nbs_do_servico("010101")[0][0])
    n.trib.ind_op = "100301"
    n.trib.perc_tributos_sn = Decimal("6.00")
    n.valor = Decimal("1500.00")
    n.numero = 7
    n.competencia = dt.date(2026, 12, 20)
    n.emissao = dt.datetime(2026, 12, 21, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
    return n


NS = "http://www.sped.fazenda.gov.br/nfse"


class GovernoSimulado:
    """Responde como a Sefin Nacional, em memória, para testar o fluxo.

    Guarda as notas que "gerou" por identificador de DPS. `falha` programa o que
    acontece no próximo envio: 'rejeita', 'cai_antes' (não recebe), 'cai_depois'
    (recebe, gera e a resposta se perde).
    """

    def __init__(self):
        self.notas: dict[str, tuple[str, bytes]] = {}
        self.eventos: dict[str, bytes] = {}
        self.falha: str | None = None
        self.chamadas: list[tuple[str, str]] = []
        self.envios = 0

    def _resp(self, status: int, dado: dict):
        from notadireta.sefin import Resposta

        return Resposta(status, json.dumps(dado).encode("utf-8"))

    def _gera_nfse(self, dps_xml: bytes) -> tuple[str, bytes]:
        dps = etree.fromstring(dps_xml)
        inf = dps.find(f"{{{NS}}}infDPS")
        ident = inf.get("Id")
        numero = len(self.notas) + 1
        chave = (ident[3:10] + "2" + ident[10:25] + f"{numero:013d}" + "2612" + ident[25:30] + "ABCD")
        chave = (chave + "0" * 50)[:49] + "1"
        nfse = etree.Element(f"{{{NS}}}NFSe", nsmap={None: NS})
        nfse.set("versao", "1.02")
        i = etree.SubElement(nfse, f"{{{NS}}}infNFSe")
        i.set("Id", "NFS" + chave)
        for nome, valor in (("xLocEmi", "Porto Alegre"), ("xLocPrestacao", "Porto Alegre"), ("nNFSe", str(numero)),
                            ("xTribNac", "Serviço de teste"), ("cStat", "100"), ("dhProc", "2026-12-21T10:31:00-03:00")):
            etree.SubElement(i, f"{{{NS}}}{nome}").text = valor
        emit = etree.SubElement(i, f"{{{NS}}}emit")
        etree.SubElement(emit, f"{{{NS}}}CNPJ").text = inf.findtext(f"{{{NS}}}prest/{{{NS}}}CNPJ")
        etree.SubElement(emit, f"{{{NS}}}xNome").text = "EMPRESA DE TESTE LTDA"
        val = etree.SubElement(i, f"{{{NS}}}valores")
        etree.SubElement(val, f"{{{NS}}}vLiq").text = inf.findtext(f"{{{NS}}}valores/{{{NS}}}vServPrest/{{{NS}}}vServ")
        i.append(dps)
        return chave, etree.tostring(nfse, xml_declaration=True, encoding="UTF-8")

    def __call__(self, metodo: str, url: str, corpo: bytes | None, cabecalhos: dict):
        from notadireta.sefin import SemConexao

        caminho = url.split("nfse.gov.br", 1)[-1]
        self.chamadas.append((metodo, caminho))
        dado = json.loads(corpo) if corpo else {}
        if metodo == "POST" and caminho.endswith("/nfse"):
            self.envios += 1
            falha, self.falha = self.falha, None
            if falha == "cai_antes":
                raise SemConexao("Sem conexão com o servidor do governo: simulado")
            xml = gzip.decompress(base64.b64decode(dado["dpsXmlGZipB64"]))
            ident = etree.fromstring(xml).find(f"{{{NS}}}infDPS").get("Id")
            if falha == "rejeita":
                return self._resp(400, {"idDPS": ident, "erros": [{"codigo": "E0160", "descricao": "Opção do Simples Nacional não confere com o cadastro."}]})
            if ident in self.notas:
                return self._resp(400, {"idDPS": ident, "erros": [{"codigo": "E0014", "descricao": "DPS já utilizada."}]})
            chave, nfse = self._gera_nfse(xml)
            self.notas[ident] = (chave, nfse)
            if falha == "cai_depois":
                raise SemConexao("O servidor do governo demorou demais para responder.")
            return self._resp(201, {"tipoAmbiente": 2, "idDps": ident, "chaveAcesso": chave,
                                    "nfseXmlGZipB64": base64.b64encode(gzip.compress(nfse)).decode(), "alertas": []})
        if metodo == "GET" and "/dps/" in caminho:
            ident = caminho.rsplit("/", 1)[-1]
            if ident in self.notas:
                return self._resp(200, {"idDps": ident, "chaveAcesso": self.notas[ident][0]})
            return self._resp(404, {"erro": {"codigo": "E0000", "descricao": "DPS não encontrada"}})
        if metodo == "POST" and caminho.endswith("/eventos"):
            chave = caminho.split("/nfse/")[1].split("/")[0]
            if self.falha == "rejeita_evento":
                self.falha = None
                return self._resp(400, {"erro": {"codigo": "E0840", "descricao": "Prazo de cancelamento expirado."}})
            xml = gzip.decompress(base64.b64decode(dado["pedidoRegistroEventoXmlGZipB64"]))
            self.eventos[chave] = xml
            return self._resp(201, {"eventoXmlGZipB64": base64.b64encode(gzip.compress(b"<evento/>")).decode()})
        if metodo == "GET" and "/nfse/" in caminho:
            chave = caminho.rsplit("/", 1)[-1]
            for c, xml in self.notas.values():
                if c == chave:
                    return self._resp(200, {"chaveAcesso": c, "nfseXmlGZipB64": base64.b64encode(gzip.compress(xml)).decode()})
            return self._resp(404, {})
        if metodo == "GET" and caminho.endswith("/convenio"):
            return self._resp(200, {"parametrosConvenio": {"aderenteEmissorNacional": 1}})
        return self._resp(404, {})


@pytest.fixture
def governo():
    return GovernoSimulado()


@pytest.fixture
def emissor(cert, governo):
    from notadireta import banco as B, dps as D, emissao as E, sefin as S

    banco = B.Banco()
    banco.gravar_emitente(D.Emitente(documento=CNPJ_TESTE, nome="Fulano de Tal MEI", regime=D.MEI, municipio="4314902"))
    cliente = S.Cliente(cert, S.HOMOLOGACAO, transporte=governo)
    em = E.Emissor(banco, cert, cliente)
    yield em
    banco.fechar()
