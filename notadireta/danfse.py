"""DANFSe: documento auxiliar da NFS-e em PDF, uma página A4.

Segue a Nota Técnica SE/CGNFS-e nº 008, versão 1.03.01 (15/12/2026), modelo
"DANFSe Padrão" do Anexo I: blocos e ordem dos campos, grade de quatro colunas
(0,30 / 5,41 / 10,51 / 15,62 cm), fontes e tamanhos (itens 2.2 a 2.5).

Só imprime o que está no XML da NFS-e (item 2.1); campo sem dado leva um traço
(nota 14). A API do governo que gerava este PDF foi suspensa em 03/08/2026.
"""
from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from . import tabelas, xmlu
from .documentos import formata_cep, formata_cnpj, formata_cpf, formata_telefone
from .nfse import NS

LOGO = Path(__file__).resolve().parent / "dados" / "logo-nfse.jpg"  # JPEG: a biblioteca de PDF lê sem depender de outra
URL_CONSULTA = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave="

# Grade do modelo (cm, a partir da borda esquerda do papel)
X = [0.30 * cm, 5.41 * cm, 10.51 * cm, 15.62 * cm]
LARG = 20.40 * cm
COL = 5.10 * cm
DIR = X[0] + LARG
TOPO = A4[1] - 0.30 * cm
BASE = 0.30 * cm
LINHA = 0.63 * cm          # altura de uma linha de campos
CINZA = 0.95               # sombreamento de 5%
RECUO = 0.07 * cm

TP_EMIT = {"1": "Prestador", "2": "Tomador", "3": "Intermediário"}
SITUACAO = {
    "100": "NFS-e Gerada",
    "102": "NFS-e de Decisão Judicial ou Administrativa",
    "103": "NFS-e Avulsa",
    "107": "NFS-e MEI",
}
FINALIDADE = {"0": "NFS-e regular", "1": "NFS-e de crédito", "2": "NFS-e de débito"}
AMB_GER = {"1": "Sistema Próprio do Município", "2": "Sefin Nacional NFS-e"}
TP_AMB = {"1": "Produção", "2": "Homologação"}
OP_SN = {
    "1": "Não Optante",
    "2": "Optante - Microempreendedor Individual (MEI)",
    "3": "Optante - Microempresa ou Empresa de Pequeno Porte (ME/EPP)",
    "4": "Optante Pendente",
}
REG_AP_SN = {
    "1": "Regime de apuração dos tributos federais e municipal pelo SN",
    "2": "Regime de apuração dos tributos federais pelo SN e ISSQN por fora do SN conforme respectiva legislação municipal do tributo",
    "3": "Regime de apuração dos tributos federais e municipal por fora do SN conforme respectivas legislações federal e municipal de cada tributo",
}
REG_AP_IBSCBS = {
    "1": "IBS e CBS apurados pelo SN",
    "2": "CBS apurada pelo SN e IBS apurado pelo regime regular",
    "3": "IBS e CBS apurados pelo regime regular",
}
TRIB_ISSQN = {"1": "Operação tributável", "2": "Imunidade", "3": "Exportação de serviço", "4": "Não Incidência"}
RET_ISSQN = {"1": "Não Retido", "2": "Retido pelo Tomador", "3": "Retido pelo Intermediario"}
REG_ESP = {
    "1": "Ato Cooperado (Cooperativa)", "2": "Estimativa", "3": "Microempresa Municipal",
    "4": "Notário ou Registrador", "5": "Profissional Autônomo", "6": "Sociedade de Profissionais", "9": "Outros",
}
IMUNIDADE = {
    "0": "Imunidade (tipo não informado na nota de origem)",
    "1": "Patrimônio, renda ou serviços, uns dos outros (CF88, Art 150, VI, a)",
    "2": "Templos de qualquer culto (CF88, Art 150, VI, b)",
    "3": "Partidos políticos, sindicatos, educação e assistência social (CF88, Art 150, VI, c)",
    "4": "Livros, jornais, periódicos e o papel destinado a sua impressão (CF88, Art 150, VI, d)",
    "5": "Fonogramas e videofonogramas musicais produzidos no Brasil (CF88, Art 150, VI, e)",
}
SUSPENSAO = {"1": "Exigibilidade Suspensa por Decisão Judicial", "2": "Exigibilidade Suspensa por Processo Administrativo"}
TP_BM = {"1": "Isenção", "2": "Redução da BC em %", "3": "Redução da BC em R$", "4": "Alíquota Diferenciada"}

_fontes: tuple[str, str, str] | None = None


def _carrega_fontes() -> tuple[str, str, str]:
    """(rótulo normal, rótulo negrito, conteúdo): Arial e Microsoft Sans Serif do
    Windows, como pede o item 2.4; sem elas, as equivalentes embutidas no PDF."""
    global _fontes
    if _fontes is None:
        pasta = Path("C:/Windows/Fonts")
        try:
            pdfmetrics.registerFont(TTFont("ND-Arial", str(pasta / "arial.ttf")))
            pdfmetrics.registerFont(TTFont("ND-ArialBd", str(pasta / "arialbd.ttf")))
            pdfmetrics.registerFont(TTFont("ND-MSSans", str(pasta / "micross.ttf")))
            _fontes = ("ND-Arial", "ND-ArialBd", "ND-MSSans")
        except Exception:  # fonte ausente ou ilegível: o documento sai do mesmo jeito
            _fontes = ("Helvetica", "Helvetica-Bold", "Helvetica")
    return _fontes


# --- leitura do XML ----------------------------------------------------------------

class _Xml:
    def __init__(self, xml):
        raiz = xml if hasattr(xml, "tag") else xmlu.analisa(xml)
        if raiz.tag != f"{{{NS}}}NFSe":
            raise ValueError("O XML não é uma NFS-e do padrão nacional.")
        self.inf = raiz.find(f"{{{NS}}}infNFSe")
        if self.inf is None:
            raise ValueError("NFS-e sem o grupo de informações.")
        self.dps = self.inf.find(f"{{{NS}}}DPS/{{{NS}}}infDPS")

    @staticmethod
    def _acha(no, caminho: str):
        if no is None:
            return None
        return no.find("/".join(f"{{{NS}}}{p}" for p in caminho.split("/")))

    def n(self, caminho: str) -> str:
        """Texto de um campo do grupo da NFS-e."""
        e = self._acha(self.inf, caminho)
        return (e.text or "").strip() if e is not None else ""

    def d(self, caminho: str) -> str:
        """Texto de um campo da DPS."""
        e = self._acha(self.dps, caminho)
        return (e.text or "").strip() if e is not None else ""

    def tem(self, caminho: str) -> bool:
        return self._acha(self.dps, caminho) is not None


def _traco(texto: str | None) -> str:
    texto = (texto or "").strip()
    return texto if texto else "-"


def _dinheiro(texto: str) -> str:
    if not texto:
        return "-"
    try:
        v = Decimal(texto)
    except ArithmeticError:
        return texto
    inteiro, _, cent = f"{abs(v):.2f}".partition(".")
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return f"{'-' if v < 0 else ''}R$ {'.'.join(grupos)},{cent}"


def _perc(texto: str) -> str:
    if not texto:
        return "-"
    try:
        return f"{Decimal(texto):.2f}".replace(".", ",") + " %"
    except ArithmeticError:
        return texto


def _soma(*textos: str) -> str:
    valores = [Decimal(t) for t in textos if t]
    return f"{sum(valores):.2f}" if valores else ""


def _data(texto: str) -> str:
    return f"{texto[8:10]}/{texto[5:7]}/{texto[:4]}" if len(texto) >= 10 else _traco(texto)


def _data_hora(texto: str) -> str:
    return f"{_data(texto)} {texto[11:19]}" if len(texto) >= 19 else _data(texto)


def _doc(cnpj: str, cpf: str, nif: str = "") -> str:
    if cnpj:
        return formata_cnpj(cnpj)
    if cpf:
        return formata_cpf(cpf)
    return _traco(nif)


def _mun_uf(codigo: str, cidade_ext: str = "") -> str:
    m = tabelas.municipio(codigo)
    if m:
        return f"{m[1]} / {m[2]}"
    return _traco(cidade_ext)


def _ibge_cep(codigo: str, cep: str, postal_ext: str = "") -> str:
    if codigo or cep:
        return f"{_traco(codigo)} / {formata_cep(cep) if cep else '-'}"
    return f"{postal_ext} (ext)" if postal_ext else "-"


def _servico_fmt(cod: str) -> str:
    return tabelas.formata_servico(cod) if cod else "-"


# --- desenho ------------------------------------------------------------------------

class _Folha:
    def __init__(self):
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4, pageCompression=1)
        self.arial, self.negrito, self.conteudo = _carrega_fontes()
        self.y = TOPO

    def largura(self, texto: str, fonte: str, tam: float) -> float:
        return pdfmetrics.stringWidth(texto, fonte, tam)

    def corta(self, texto: str, fonte: str, tam: float, largura: float) -> str:
        """Texto que cabe na largura, com reticências quando passa (item 2.1)."""
        if self.largura(texto, fonte, tam) <= largura:
            return texto
        while texto and self.largura(texto + "...", fonte, tam) > largura:
            texto = texto[:-1]
        return texto.rstrip() + "..."

    def quebra(self, texto: str, fonte: str, tam: float, largura: float) -> list[str]:
        linhas: list[str] = []
        for paragrafo in texto.replace("\r", "").split("\n"):
            atual = ""
            for palavra in paragrafo.split(" "):
                tentativa = f"{atual} {palavra}".strip()
                if self.largura(tentativa, fonte, tam) <= largura:
                    atual = tentativa
                    continue
                if atual:
                    linhas.append(atual)
                while self.largura(palavra, fonte, tam) > largura:  # palavra maior que a linha
                    corte = len(palavra)
                    while corte > 1 and self.largura(palavra[:corte], fonte, tam) > largura:
                        corte -= 1
                    linhas.append(palavra[:corte])
                    palavra = palavra[corte:]
                atual = palavra
            linhas.append(atual)
        return linhas

    def sombra(self, x: float, y: float, larg: float, alt: float) -> None:
        self.c.setFillGray(CINZA)
        self.c.rect(x, y - alt, larg, alt, stroke=0, fill=1)
        self.c.setFillGray(0)

    def divisor(self) -> None:
        self.c.setLineWidth(0.5)
        self.c.line(X[0], self.y, DIR, self.y)

    def titulo_bloco(self, texto: str, sombreado: bool = True, colunas: int = 1) -> None:
        if sombreado:
            self.sombra(X[0], self.y, COL * colunas, LINHA)
        self.c.setFont(self.negrito, 7)
        self.c.drawString(X[0] + RECUO, self.y - 0.30 * cm, texto)

    def campo(self, col: int, rotulo: str, valor: str, colunas: int = 1, y: float | None = None,
              tam_rotulo: float = 6, destaque: bool = False) -> None:
        """Rótulo em negrito e, abaixo, o conteúdo, na coluna `col` (0 a 3)."""
        y = self.y if y is None else y
        x = X[col] + RECUO
        largura = COL * colunas - 2 * RECUO
        self.c.setFont(self.negrito, tam_rotulo)
        self.c.drawString(x, y - 0.24 * cm, self.corta(rotulo, self.negrito, tam_rotulo, largura))
        self.c.setFont(self.negrito if destaque else self.conteudo, 7)
        fonte = self.negrito if destaque else self.conteudo
        self.c.drawString(x, y - 0.50 * cm, self.corta(_traco(valor), fonte, 7, largura))

    def linha_campos(self, campos: list[tuple[int, str, str, int]]) -> None:
        for col, rotulo, valor, colunas in campos:
            self.campo(col, rotulo, valor, colunas)
        self.y -= LINHA

    def aviso_bloco(self, texto: str) -> None:
        """Bloco suprimido: uma linha só com o aviso (itens 2.3.1 e 2.3.2)."""
        alt = 0.36 * cm
        self.sombra(X[0], self.y, LARG, alt)
        self.c.setFont(self.negrito, 7)
        self.c.drawString(X[0] + RECUO, self.y - 0.25 * cm, texto)
        self.y -= alt
        self.divisor()

    def texto_livre(self, linhas: list[str], tam: float = 7, entre: float = 0.30 * cm) -> None:
        self.c.setFont(self.conteudo, tam)
        for linha in linhas:
            self.y -= entre
            self.c.drawString(X[0] + RECUO, self.y + 0.07 * cm, linha)
        self.y -= 0.08 * cm


def _pessoa(f: _Folha, titulo: str, x: _Xml, grupo: str, com_im: bool = True) -> None:
    """Blocos Tomador, Destinatário e Intermediário (mesma disposição do modelo)."""
    g = lambda c: x.d(f"{grupo}/{c}")  # noqa: E731
    f.titulo_bloco(titulo)
    campos = [(1, "CNPJ / CPF / NIF", _doc(g("CNPJ"), g("CPF"), g("NIF")), 1)]
    if com_im:
        campos.append((2, "Indicador Municipal (Inscrição)", g("IM"), 1))
    campos.append((3, "Telefone", formata_telefone(g("fone")), 1))
    f.linha_campos(campos)
    f.linha_campos([
        (0, "Nome / Nome Empresarial", g("xNome"), 2),
        (2, "Município / Sigla UF", _mun_uf(g("end/endNac/cMun"), g("end/endExt/xCidade")), 1),
        (3, "Código IBGE / CEP", _ibge_cep(g("end/endNac/cMun"), g("end/endNac/CEP"), g("end/endExt/cEndPost")), 1),
    ])
    endereco = ", ".join(p for p in (g("end/xLgr"), g("end/nro"), g("end/xCpl"), g("end/xBairro")) if p)
    if endereco or g("email"):  # nota 1: a linha some quando não há endereço nem e-mail
        f.linha_campos([(0, "Endereço", endereco, 2), (2, "E-mail", g("email"), 2)])
    f.divisor()


def gerar(xml_nfse, cancelada: bool = False, substituida: bool = False) -> bytes:
    """Gera o PDF do DANFSe a partir do XML da NFS-e. Lança ValueError se o XML não for uma NFS-e."""
    x = _Xml(xml_nfse)
    f = _Folha()
    c = f.c
    chave = (x.inf.get("Id") or "")[3:]
    homologacao = x.d("tpAmb") == "2"
    c.setTitle(f"DANFSe {x.n('nNFSe')}")
    c.setAuthor(x.n("emit/xNome"))

    # --- Cabeçalho (item 2.4.3) ---
    alt = 1.16 * cm
    f.sombra(X[0], f.y, LARG, alt)
    if LOGO.exists():
        # Pelo caminho do arquivo, o JPEG entra no PDF sem passar por biblioteca de imagem.
        c.drawInlineImage(str(LOGO), 0.49 * cm, f.y - 1.02 * cm, width=4.0 * cm, height=0.85 * cm, preserveAspectRatio=True, anchor="w")
    centro = X[1] + COL
    c.setFont(f.negrito, 9)
    if homologacao:
        c.drawCentredString(centro, f.y - 0.36 * cm, "DANFSe v2.1")
        c.drawCentredString(centro, f.y - 0.70 * cm, "Documento Auxiliar da NFS-e")
        c.setFillColorRGB(1, 0, 0)
        c.drawCentredString(centro, f.y - 1.04 * cm, "NFS-e SEM VALIDADE JURÍDICA")
        c.setFillGray(0)
    else:
        c.drawCentredString(centro, f.y - 0.48 * cm, "DANFSe v2.1")
        c.drawCentredString(centro, f.y - 0.86 * cm, "Documento Auxiliar da NFS-e")
    uf_emit = x.n("emit/enderNac/UF")
    municipio = x.n("xLocEmi") + (f" / {uf_emit}" if uf_emit else "")
    if not x.d("serv/cServ/cTribNac").startswith("99"):
        c.setFont(f.conteudo, 8)
        linhas = f.quebra(f"Município: {municipio}", f.conteudo, 8, COL - 2 * RECUO)[:2]
        for i, linha in enumerate(linhas):
            c.drawString(X[3] + RECUO, f.y - (0.32 + 0.30 * i) * cm, linha)
    c.setFont(f.conteudo, 6)
    c.drawString(X[3] + RECUO, f.y - 0.86 * cm, f"Ambiente Gerador: {AMB_GER.get(x.n('ambGer'), _traco(x.n('ambGer')))}")
    c.drawString(X[3] + RECUO, f.y - 1.08 * cm, f"Tipo de Ambiente: {TP_AMB.get(x.d('tpAmb'), _traco(x.d('tpAmb')))}")
    f.y -= alt
    f.divisor()

    # --- Dados da NFS-e (item 2.1.2) ---
    topo_dados = f.y
    c.setFont(f.negrito, 7)
    c.drawString(X[0] + RECUO, f.y - 0.28 * cm, "CHAVE DE ACESSO DA NFS-e")
    c.setFont(f.conteudo, 7)
    c.drawString(X[0] + RECUO, f.y - 0.60 * cm, _traco(chave))
    f.y -= 0.77 * cm
    alt_linha = 0.67 * cm
    for trio in (
        (("NÚMERO DA NFS-e", x.n("nNFSe")), ("COMPETÊNCIA DA NFS-e", _data(x.d("dCompet"))), ("DATA E HORA DA EMISSÃO DA NFS-e", _data_hora(x.n("dhProc")))),
        (("NÚMERO DA DPS", x.d("nDPS")), ("SÉRIE DA DPS", x.d("serie")), ("DATA E HORA DA EMISSÃO DA DPS", _data_hora(x.d("dhEmi")))),
        (("EMITENTE DA NFS-e", TP_EMIT.get(x.d("tpEmit"), x.d("tpEmit"))), ("SITUAÇÃO DA NFS-e", SITUACAO.get(x.n("cStat"), x.n("cStat"))),
         ("FINALIDADE", FINALIDADE.get(x.d("finNFSe") or "0", x.d("finNFSe")))),
    ):
        if trio[0][0].startswith("EMITENTE"):
            f.sombra(X[0], f.y, COL, alt_linha)
        for col, (rotulo, valor) in enumerate(trio):
            f.campo(col, rotulo, valor, tam_rotulo=7)
        f.y -= alt_linha
    # QR Code (X 17,48 cm; Y 1,67 cm; 1,52 x 1,52 cm) e a frase abaixo dele
    lado = 1.52 * cm
    qr = QrCodeWidget(URL_CONSULTA + chave, barLevel="M", barBorder=0)
    lim = qr.getBounds()
    desenho = Drawing(lado, lado, transform=[lado / (lim[2] - lim[0]), 0, 0, lado / (lim[3] - lim[1]), 0, 0])
    desenho.add(qr)
    renderPDF.draw(desenho, c, 17.48 * cm, A4[1] - 1.67 * cm - lado)
    c.setFont(f.conteudo, 6)
    frase = ("A autenticidade desta NFS-e pode ser verificada", "pela leitura deste código QR ou pela consulta da", "chave de acesso no portal nacional da NFS-e")
    for i, linha in enumerate(frase):
        c.drawString(15.80 * cm, A4[1] - (3.52 + 0.22 * i) * cm, linha)
    assert f.y <= topo_dados
    f.divisor()

    # --- Prestador / Fornecedor (item 2.1.3) ---
    f.titulo_bloco("PRESTADOR / FORNECEDOR")
    f.linha_campos([
        (1, "CNPJ / CPF / NIF", _doc(x.n("emit/CNPJ") or x.d("prest/CNPJ"), x.n("emit/CPF") or x.d("prest/CPF"), x.d("prest/NIF")), 1),
        (2, "Indicador Municipal (Inscrição)", x.n("emit/IM") or x.d("prest/IM"), 1),
        (3, "Telefone", formata_telefone(x.n("emit/fone") or x.d("prest/fone")), 1),
    ])
    cmun = x.n("emit/enderNac/cMun")
    f.linha_campos([
        (0, "Nome / Nome Empresarial", x.n("emit/xNome") or x.d("prest/xNome"), 2),
        (2, "Município / Sigla UF", _mun_uf(cmun), 1),
        (3, "Código IBGE / CEP", _ibge_cep(cmun, x.n("emit/enderNac/CEP")), 1),
    ])
    endereco = ", ".join(p for p in (x.n("emit/enderNac/xLgr"), x.n("emit/enderNac/nro"), x.n("emit/enderNac/xCpl"), x.n("emit/enderNac/xBairro")) if p)
    email = x.n("emit/email") or x.d("prest/email")
    if endereco or email:
        f.linha_campos([(0, "Endereço", endereco, 2), (2, "E-mail", email, 2)])
    op = x.d("prest/regTrib/opSimpNac")
    f.linha_campos([
        (0, "Simples Nacional na Data de Competência", OP_SN.get(op, op), 1),
        (1, "Regime de Apuração Tributária pelo SN", REG_AP_SN.get(x.d("prest/regTrib/regApTribSN"), x.d("prest/regTrib/regApTribSN")), 2),
        (3, "Reg. Apur. Tributária pelo SN para IBS/CBS", REG_AP_IBSCBS.get(x.d("prest/regTrib/regApIBSCBSSN"), x.d("prest/regTrib/regApIBSCBSSN")), 1),
    ])
    f.divisor()

    # --- Tomador, destinatário e intermediário (itens 2.1.4 a 2.1.6 e 2.3) ---
    tem_tomador = x.tem("toma")
    if tem_tomador:
        _pessoa(f, "TOMADOR / ADQUIRENTE", x, "toma")
    else:
        f.aviso_bloco("TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")
    if x.tem("dest"):
        _pessoa(f, "DESTINATÁRIO DA OPERAÇÃO", x, "dest", com_im=False)
    elif tem_tomador and x.d("indDest") in ("", "0"):
        f.aviso_bloco("O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO")
    else:
        f.aviso_bloco("DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")
    if x.tem("interm"):
        _pessoa(f, "INTERMEDIÁRIO DA OPERAÇÃO", x, "interm")
    else:
        f.aviso_bloco("INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")

    # --- Serviço prestado (item 2.1.7): a descrição ocupa o espaço que sobrar ---
    f.titulo_bloco("SERVIÇO PRESTADO")
    cod_nac, cod_mun = x.d("serv/cServ/cTribNac"), x.d("serv/cServ/cTribMun")
    pais = x.d("serv/locPrest/cPaisPrestacao")
    local = _mun_uf(x.d("serv/locPrest/cLocPrestacao"), x.n("xLocPrestacao")) + (f" / {pais}" if pais else "")
    f.linha_campos([
        (1, "Código de Tributação Nacional / Municipal", _servico_fmt(cod_nac) + (f" / {cod_mun}" if cod_mun else ""), 1),
        (2, "Código da NBS", tabelas.formata_nbs(x.d("serv/cServ/cNBS")), 1),
        (3, "Local da Prestação / Sigla UF / País", local, 1),
    ])
    desc_cod = x.n("xTribMun") or x.n("xTribNac")
    if desc_cod:
        f.texto_livre(f.quebra(desc_cod, f.conteudo, 7, LARG - 2 * RECUO)[:2])
    atv = x.d("serv/cServ/cAtvSN")
    if atv:
        f.linha_campos([(0, "Código da Atividade do Simples Nacional", atv, 4)])
    y_descricao = f.y  # o texto entra depois de se saber a altura dos blocos de baixo

    # Blocos de baixo: montados de trás para a frente a partir da base da página.
    blocos: list = []

    # Tributação municipal (item 2.1.8, nota 4)
    def bloco_issqn():
        if x.d("valores/trib/tribMun/tribISSQN") == "4" or not x.tem("valores/trib/tribMun"):
            f.aviso_bloco("TRIBUTAÇÃO MUNICIPAL (ISSQN) - OPERAÇÃO NÃO SUJEITA AO ISSQN")
            return
        f.titulo_bloco("TRIBUTAÇÃO MUNICIPAL (ISSQN)")
        t = x.d("valores/trib/tribMun/tribISSQN")
        incid = _mun_uf(x.n("cLocIncid"), x.n("xLocIncid"))
        pais_res = x.d("valores/trib/tribMun/cPaisResult")
        f.linha_campos([
            (1, "Tipo de Tributação do ISSQN", TRIB_ISSQN.get(t, t), 1),
            (2, "Município / Sigla UF / País de Incidência do ISSQN", incid + (f" / {pais_res}" if pais_res else ""), 2),
        ])
        reg = x.d("prest/regTrib/regEspTrib")
        imun = x.d("valores/trib/tribMun/tpImunidade")
        susp = x.d("valores/trib/tribMun/exigSusp/tpSusp")
        proc = x.d("valores/trib/tribMun/exigSusp/nProcesso")
        if (reg and reg != "0") or imun or susp or proc:  # nota 6
            f.linha_campos([
                (0, "Regime Especial de Tributação do ISSQN", REG_ESP.get(reg, ""), 1),
                (1, "Tipo de Imunidade do ISSQN", IMUNIDADE.get(imun, imun), 1),
                (2, "Suspensão da Exigibilidade do ISSQN", SUSPENSAO.get(susp, susp), 1),
                (3, "Número Processo Suspensão", proc, 1),
            ])
        bm, calc_bm = x.n("valores/tpBM"), x.n("valores/vCalcBM")
        ajuste = _soma(x.n("valores/vCalcAjusteBCISSQN"), x.d("valores/vAjusteBC/vAjusteBCISSQN"))
        desc = x.d("valores/vDescCondIncond/vDescIncond")
        if bm or calc_bm or ajuste or desc:  # nota 6
            f.linha_campos([
                (0, "Benefício Municipal", TP_BM.get(bm, bm), 1),
                (1, "Cálculo do BM", _dinheiro(calc_bm), 1),
                (2, "Total de Ajustes (Deduções/Reduções)", _dinheiro(ajuste), 1),
                (3, "Desconto Incondicionado", _dinheiro(desc), 1),
            ])
        ret = x.d("valores/trib/tribMun/tpRetISSQN")
        f.linha_campos([
            (0, "BC ISSQN", _dinheiro(x.n("valores/vBC")), 1),
            (1, "Alíquota Aplicada", _perc(x.n("valores/pAliqAplic")), 1),
            (2, "Retenção do ISSQN", RET_ISSQN.get(ret, ret), 1),
            (3, "ISSQN Apurado", _dinheiro(x.n("valores/vISSQN")), 1),
        ])
        f.divisor()

    # Tributação federal (item 2.1.9)
    def bloco_federal():
        f.titulo_bloco("TRIBUTAÇÃO FEDERAL (EXCETO CBS)")
        fed = "valores/trib/tribFed"
        f.linha_campos([
            (1, "IRRF", _dinheiro(x.d(f"{fed}/vRetIRRF")), 1),
            (2, "Contribuição Previdenciária - Retida", _dinheiro(x.d(f"{fed}/vRetCP")), 1),
            (3, "Contribuições Sociais - Retidas", _dinheiro(x.d(f"{fed}/vRetCSLL")), 1),
        ])
        if x.d("dCompet")[:4] <= "2026":  # nota 7: só até o fim de 2026
            f.linha_campos([
                (0, "PIS - Débito Apuração Própria", _dinheiro(x.d(f"{fed}/piscofins/vPis")), 1),
                (1, "COFINS - Débito Apuração Própria", _dinheiro(x.d(f"{fed}/piscofins/vCofins")), 1),
                (2, "Descrição Contrib. Sociais - Retidas", "", 2),
            ])
        f.divisor()

    # IBS e CBS (item 2.1.10)
    def bloco_ibscbs():
        f.titulo_bloco("TRIBUTAÇÃO IBS / CBS")
        v = "IBSCBS/valores"
        cst, cclass = x.d(f"{v}/trib/CST"), x.d(f"{v}/trib/cClassTrib")
        cod_inc = x.n("IBSCBS/cLocalidadeIncid")
        partes = [p for p in (x.d("IBSCBS/cIndOp"), cod_inc, _mun_uf(cod_inc, x.n("IBSCBS/xLocalidadeIncid")) if (cod_inc or x.n("IBSCBS/xLocalidadeIncid")) else "") if p]
        f.linha_campos([
            (1, "CST / cClassTrib", f"{cst} / {cclass}" if cst or cclass else "", 1),
            (2, "Indicador de Operação / Código IBGE Incidência / Município Incidência / Sigla UF", " / ".join(partes), 2),
        ])
        ajuste = _soma(x.n(f"{v}/vCalcAjusteBCIBSCBS"), x.n(f"{v}/vCalcAjusteBCLocImoveis"))
        red = [x.n(f"{v}/uf/pRedAliqUF"), x.n(f"{v}/mun/pRedAliqMun"), x.n(f"{v}/fed/pRedAliqCBS")]
        aliq = [x.n(f"{v}/uf/pIBSUF"), x.n(f"{v}/mun/pIBSMun")]
        f.linha_campos([
            (0, "Ajustes da Base de Cálculo", _dinheiro(ajuste), 1),
            (1, "Base de Cálculo Após Ajustes", _dinheiro(x.n(f"{v}/vBC")), 1),
            (2, "Red. Alíquota IBS / Red. Alíquota CBS", " / ".join(_perc(r) for r in red) if any(red) else "", 1),
            (3, "Alíquota - IBS UF / IBS Mun", " / ".join(_perc(a) for a in aliq) if any(aliq) else "", 1),
        ])
        t = "IBSCBS/totCIBS"
        f.linha_campos([
            (0, "Alíq. Efetiva Municipal - IBS", _perc(x.n(f"{v}/mun/pAliqEfetMun")), 1),
            (1, "Valor Apurado Municipal - IBS", _dinheiro(x.n(f"{t}/gIBS/gIBSMunTot/vIBSMun")), 1),
            (2, "Alíq. Efetiva Estadual - IBS", _perc(x.n(f"{v}/uf/pAliqEfetUF")), 1),
            (3, "Valor Apurado Estadual - IBS", _dinheiro(x.n(f"{t}/gIBS/gIBSUFTot/vIBSUF")), 1),
        ])
        f.linha_campos([
            (0, "Valor Total Apurado - IBS", _dinheiro(x.n(f"{t}/gIBS/vIBSTot")), 1),
            (1, "Alíquota - CBS", _perc(x.n(f"{v}/fed/pCBS")), 1),
            (2, "Alíquota Efetiva - CBS", _perc(x.n(f"{v}/fed/pAliqEfetCBS")), 1),
            (3, "Valor Total Apurado - CBS", _dinheiro(x.n(f"{t}/gCBS/vCBS")), 1),
        ])
        f.divisor()

    # Simples Nacional (item 2.1.11, notas 5 e 6)
    def bloco_simples():
        if op in ("", "1"):
            return
        f.titulo_bloco("SIMPLES NACIONAL")
        sn = "IBSCBS/totCIBS/gTribSN"
        f.linha_campos([(1, "Receita Bruta no Simples Nacional", _dinheiro(x.n("IBSCBS/valores/vReceitaBrutaSN")), 2)])
        dados = [x.n(f"{sn}/pIBSSN"), x.n(f"{sn}/vIBSSN"), x.n(f"{sn}/pCBSSN"), x.n(f"{sn}/vCBSSN")]
        if any(dados):
            f.linha_campos([
                (0, "Alíq. Total do IBS no Simples Nacional", _perc(dados[0]), 1),
                (1, "Valor Apurado do IBS no Simples Nacional", _dinheiro(dados[1]), 1),
                (2, "Alíq. da CBS no Simples Nacional", _perc(dados[2]), 1),
                (3, "Valor Apurado da CBS no Simples Nacional", _dinheiro(dados[3]), 1),
            ])
        f.divisor()

    # Valor total (item 2.1.12)
    def bloco_total():
        alt_t = 0.67 * cm
        f.sombra(X[0], f.y, COL, alt_t)
        f.c.setFont(f.negrito, 7)  # f.c, não c: este bloco também roda na folha de medição
        f.c.drawString(X[0] + RECUO, f.y - 0.30 * cm, "VALOR TOTAL DA NFS-e")
        f.campo(1, "VALOR DA OPERAÇÃO / SERVIÇO", _dinheiro(x.d("valores/vServPrest/vServ")), tam_rotulo=7)
        f.campo(2, "Desconto Incondicionado", _dinheiro(x.d("valores/vDescCondIncond/vDescIncond")))
        f.campo(3, "Desconto Condicionado", _dinheiro(x.d("valores/vDescCondIncond/vDescCond")))
        f.y -= alt_t
        f.sombra(X[3], f.y, COL, alt_t)
        liquido = x.n("valores/vLiq")
        total_nf = x.n("IBSCBS/totCIBS/vTotNF") or liquido  # sem o grupo IBS/CBS vale o líquido
        f.campo(0, "Total das Retenções (ISSQN / Federais)", _dinheiro(x.n("valores/vTotalRet")))
        f.campo(1, "VALOR LÍQUIDO DA NFS-e", _dinheiro(liquido), tam_rotulo=7, destaque=True)
        f.campo(2, "Total do IBS/CBS", _dinheiro(_soma(x.n("IBSCBS/totCIBS/gIBS/vIBSTot"), x.n("IBSCBS/totCIBS/gCBS/vCBS"))))
        f.campo(3, "VALOR LÍQUIDO DA NFS-e + IBS/CBS", _dinheiro(total_nf), tam_rotulo=7, destaque=True)
        f.y -= alt_t
        f.divisor()

    blocos = [bloco_issqn, bloco_federal, bloco_ibscbs, bloco_simples, bloco_total]

    # Informações complementares (item 2.1.13, notas 8 a 12)
    info: list[str] = []
    if x.d("subst/chSubstda"):
        info.append(f"NFS-e Subst.: {x.d('subst/chSubstda')}")
    obra = "serv/obra"
    if x.tem(obra):
        pares = [("Cód. Obra", x.d(f"{obra}/cObra")), ("CIB", x.d(f"{obra}/cCIB")), ("CEP", x.d(f"{obra}/end/CEP")),
                 ("CEP Ext.", x.d(f"{obra}/end/endExt/cEndPost")), ("Logradouro", x.d(f"{obra}/end/xLgr")),
                 ("Número", x.d(f"{obra}/end/nro")), ("Complemento", x.d(f"{obra}/end/xCpl")), ("Bairro", x.d(f"{obra}/end/xBairro"))]
        texto = "; ".join(f"Inf. Obra - {r}: {v}" for r, v in pares if v)
        if x.d(f"{obra}/inscImobFisc"):
            texto += f"; Insc. Imob.: {x.d(f'{obra}/inscImobFisc')}"
        info.append(texto)
    ev = "serv/atvEvento"
    if x.tem(ev):
        pares = [("Cod. Evt.", x.d(f"{ev}/idAtvEvt")), ("Evento", x.d(f"{ev}/xNome")), ("Início", _data(x.d(f"{ev}/dtIni")) if x.d(f"{ev}/dtIni") else ""),
                 ("Fim", _data(x.d(f"{ev}/dtFim")) if x.d(f"{ev}/dtFim") else ""), ("Local", ", ".join(p for p in (x.d(f"{ev}/end/xLgr"), x.d(f"{ev}/end/nro"), x.d(f"{ev}/end/xBairro")) if p))]
        info.append("; ".join(f"{r}: {v}" for r, v in pares if v))
    for rotulo, caminho in (("Doc. Téc.", "serv/infoCompl/idDocTec"), ("Doc. Ref.", "serv/infoCompl/docRef"), ("Pedido", "serv/infoCompl/xPed")):
        if x.d(caminho):
            info.append(f"{rotulo}: {x.d(caminho)}")
    if x.n("xOutInf"):
        info.append(x.n("xOutInf"))
    tot = "valores/trib/totTrib"
    if x.d(f"{tot}/pTotTribSN"):
        totais = f"Alíquota no Simples Nacional: {_perc(x.d(f'{tot}/pTotTribSN'))}"
    elif x.tem(f"{tot}/vTotTrib"):
        totais = ("Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: "
                  f"Federais: {_dinheiro(x.d(f'{tot}/vTotTrib/vTotTribFed'))}; Estaduais: {_dinheiro(x.d(f'{tot}/vTotTrib/vTotTribEst'))}; "
                  f"Municipais: {_dinheiro(x.d(f'{tot}/vTotTrib/vTotTribMun'))}")
    elif x.tem(f"{tot}/pTotTrib"):
        totais = ("Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: "
                  f"Federais: {_perc(x.d(f'{tot}/pTotTrib/pTotTribFed'))}; Estaduais: {_perc(x.d(f'{tot}/pTotTrib/pTotTribEst'))}; "
                  f"Municipais: {_perc(x.d(f'{tot}/pTotTrib/pTotTribMun'))}")
    else:
        totais = "Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: não informados na NFS-e"
    info_contrib = x.d("serv/infoCompl/xInfComp")

    largura_txt = LARG - 2 * RECUO
    linhas_fixas: list[str] = []
    for item in info:
        linhas_fixas += f.quebra(item, f.conteudo, 7, largura_txt)
    linhas_totais = f.quebra(totais, f.conteudo, 7, largura_txt)
    linhas_contrib = f.quebra(info_contrib, f.conteudo, 7, largura_txt) if info_contrib else []

    # Altura dos blocos de baixo: desenha numa folha de rascunho para medir.
    def mede(funcs) -> float:
        guarda_c, guarda_y = f.c, f.y
        f.c = canvas.Canvas(io.BytesIO(), pagesize=A4)
        f.y = 0
        for fn in funcs:
            fn()
        usado = -f.y
        f.c, f.y = guarda_c, guarda_y
        return usado

    alt_blocos = mede(blocos)
    entre = 0.30 * cm
    alt_titulo_info = 0.39 * cm
    alt_info_min = alt_titulo_info + entre * (len(linhas_fixas) + len(linhas_totais)) + 0.15 * cm
    desc_txt = x.d("serv/cServ/xDescServ")
    linhas_desc = f.quebra(desc_txt, f.conteudo, 7, largura_txt)
    alt_rotulo_desc = 0.30 * cm
    livre = (y_descricao - BASE) - alt_blocos - alt_info_min - alt_rotulo_desc - 0.12 * cm
    max_linhas = max(1, int(livre // entre))
    # A descrição do serviço tem prioridade; as informações do contribuinte são
    # abreviadas quando falta espaço (observação do item 2.1.13).
    cabem_desc = min(len(linhas_desc), max_linhas)
    sobra = max_linhas - cabem_desc
    cabem_contrib = min(len(linhas_contrib), max(0, sobra))
    if cabem_desc < len(linhas_desc):
        linhas_desc = linhas_desc[:cabem_desc]
        linhas_desc[-1] = f.corta(linhas_desc[-1] + " ...", f.conteudo, 7, largura_txt)
    if cabem_contrib < len(linhas_contrib):
        linhas_contrib = linhas_contrib[:cabem_contrib]
        if linhas_contrib:
            linhas_contrib[-1] = f.corta(linhas_contrib[-1] + " ...", f.conteudo, 7, largura_txt)

    c.setFont(f.negrito, 6)
    c.drawString(X[0] + RECUO, f.y - 0.22 * cm, "Descrição do Serviço")
    f.y -= alt_rotulo_desc
    f.texto_livre(linhas_desc, entre=entre)
    # O que sobrar de altura fica no quadro da descrição (item 2.3.1).
    alt_info = alt_titulo_info + entre * (len(linhas_fixas) + len(linhas_totais) + len(linhas_contrib)) + 0.15 * cm
    f.y = BASE + alt_info + alt_blocos
    f.divisor()
    for bloco in blocos:
        bloco()
    c.setFont(f.negrito, 7)
    c.drawString(X[0] + RECUO, f.y - 0.28 * cm, "INFORMAÇÕES COMPLEMENTARES")
    f.y -= alt_titulo_info - 0.05 * cm
    f.texto_livre(linhas_fixas + linhas_contrib + linhas_totais, entre=entre)

    # Borda da página (1 ponto) e marca d'água (item 2.5)
    c.setLineWidth(1)
    c.rect(X[0], BASE, LARG, TOPO - BASE, stroke=1, fill=0)
    marca_dagua = "CANCELADA" if cancelada else ("SUBSTITUÍDA" if substituida else "")
    if marca_dagua:
        c.saveState()
        c.setFillGray(0.65, 0.55)
        c.setFont(f.arial, 90)
        c.translate(A4[0] / 2, A4[1] / 2)
        c.rotate(52)
        c.drawCentredString(0, -30, marca_dagua)
        c.restoreState()
    c.showPage()
    c.save()
    return f.buf.getvalue()
