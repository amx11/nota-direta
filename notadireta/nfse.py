"""Leitura da NFS-e devolvida pelo Sistema Nacional (XML assinado pela Sefin).

Só lê: os valores de imposto que aparecem aqui foram calculados pelo governo.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from . import xmlu

NS = "http://www.sped.fazenda.gov.br/nfse"

SITUACOES = {
    "100": "NFS-e Gerada",
    "102": "NFS-e de Decisão Judicial ou Administrativa",
    "103": "NFS-e Avulsa",
    "107": "NFS-e MEI",
}


@dataclass
class Pessoa:
    documento: str = ""
    nome: str = ""
    fantasia: str = ""
    inscricao_municipal: str = ""
    logradouro: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    municipio: str = ""   # código IBGE
    uf: str = ""
    cep: str = ""
    fone: str = ""
    email: str = ""


@dataclass
class NfseLida:
    chave: str = ""
    numero: str = ""
    situacao: str = ""          # cStat
    ambiente: str = ""          # tpAmb da DPS: 1 produção, 2 homologação
    processada_em: dt.datetime | None = None
    emitida_em: dt.datetime | None = None
    competencia: dt.date | None = None
    serie_dps: str = ""
    numero_dps: str = ""
    local_emissao: str = ""
    local_prestacao: str = ""
    local_incidencia: str = ""
    cod_local_incidencia: str = ""
    servico_codigo: str = ""
    servico_nome: str = ""      # xTribNac
    servico_municipal: str = ""
    servico_nbs: str = ""
    nbs_nome: str = ""
    descricao: str = ""
    informacoes: str = ""
    outras_informacoes: str = ""
    emitente: Pessoa = field(default_factory=Pessoa)
    tomador: Pessoa = field(default_factory=Pessoa)
    intermediario: Pessoa = field(default_factory=Pessoa)
    regime: str = ""            # opSimpNac
    reg_ap_trib_sn: str = ""
    reg_esp_trib: str = ""
    trib_issqn: str = ""
    retencao_iss: str = ""
    valor_servico: Decimal | None = None
    desconto_incondicionado: Decimal | None = None
    desconto_condicionado: Decimal | None = None
    base_calculo: Decimal | None = None
    aliquota: Decimal | None = None
    iss: Decimal | None = None
    total_retido: Decimal | None = None
    ret_cp: Decimal | None = None
    ret_irrf: Decimal | None = None
    ret_csll: Decimal | None = None
    valor_liquido: Decimal | None = None
    perc_tributos_sn: Decimal | None = None
    # IBS e CBS (grupo calculado pela Sefin)
    ibscbs_base: Decimal | None = None
    ibs_uf_aliquota: Decimal | None = None
    ibs_mun_aliquota: Decimal | None = None
    cbs_aliquota: Decimal | None = None
    ibs_uf: Decimal | None = None
    ibs_mun: Decimal | None = None
    ibs_total: Decimal | None = None
    cbs: Decimal | None = None
    total_nf: Decimal | None = None
    ibscbs_local_incidencia: str = ""
    cst: str = ""
    cclass: str = ""
    ind_op: str = ""
    versao_calculadora: str = ""
    chave_substituida: str = ""


def _q(caminho: str) -> str:
    return "/".join(f"{{{NS}}}{p}" for p in caminho.split("/"))


def _t(no, caminho: str) -> str:
    if no is None:
        return ""
    e = no.find(_q(caminho))
    return (e.text or "").strip() if e is not None else ""


def _d(no, caminho: str) -> Decimal | None:
    texto = _t(no, caminho)
    if not texto:
        return None
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None


def _data_hora(texto: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _data(texto: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _pessoa_dps(no) -> Pessoa:
    """Prestador, tomador ou intermediário como declarados na DPS."""
    if no is None:
        return Pessoa()
    return Pessoa(
        documento=_t(no, "CNPJ") or _t(no, "CPF") or _t(no, "NIF"),
        nome=_t(no, "xNome"),
        inscricao_municipal=_t(no, "IM"),
        logradouro=_t(no, "end/xLgr"),
        numero=_t(no, "end/nro"),
        complemento=_t(no, "end/xCpl"),
        bairro=_t(no, "end/xBairro"),
        municipio=_t(no, "end/endNac/cMun"),
        cep=_t(no, "end/endNac/CEP"),
        fone=_t(no, "fone"),
        email=_t(no, "email"),
    )


def ler(xml) -> NfseLida:
    """Lê uma NFS-e (bytes, texto ou elemento já lido). Lança ValueError quando
    o XML não é uma NFS-e do padrão nacional."""
    raiz = xml if hasattr(xml, "tag") else xmlu.analisa(xml)
    if raiz.tag != f"{{{NS}}}NFSe":
        raise ValueError("O XML não é uma NFS-e do padrão nacional.")
    inf = raiz.find(_q("infNFSe"))
    if inf is None:
        raise ValueError("NFS-e sem o grupo de informações.")
    dps = inf.find(_q("DPS/infDPS"))
    n = NfseLida()
    ident = inf.get("Id") or ""
    n.chave = ident[3:] if ident.startswith("NFS") else ident
    n.numero = _t(inf, "nNFSe")
    n.situacao = _t(inf, "cStat")
    n.processada_em = _data_hora(_t(inf, "dhProc"))
    n.local_emissao = _t(inf, "xLocEmi")
    n.local_prestacao = _t(inf, "xLocPrestacao")
    n.local_incidencia = _t(inf, "xLocIncid")
    n.cod_local_incidencia = _t(inf, "cLocIncid")
    n.servico_nome = _t(inf, "xTribNac")
    n.servico_municipal = _t(inf, "xTribMun")
    n.nbs_nome = _t(inf, "xNBS")
    n.outras_informacoes = _t(inf, "xOutInf")
    n.versao_calculadora = _t(inf, "verCalcIBSCBS")

    emit = inf.find(_q("emit"))
    n.emitente = Pessoa(
        documento=_t(emit, "CNPJ") or _t(emit, "CPF"),
        nome=_t(emit, "xNome"),
        fantasia=_t(emit, "xFant"),
        inscricao_municipal=_t(emit, "IM"),
        logradouro=_t(emit, "enderNac/xLgr"),
        numero=_t(emit, "enderNac/nro"),
        complemento=_t(emit, "enderNac/xCpl"),
        bairro=_t(emit, "enderNac/xBairro"),
        municipio=_t(emit, "enderNac/cMun"),
        uf=_t(emit, "enderNac/UF"),
        cep=_t(emit, "enderNac/CEP"),
        fone=_t(emit, "fone"),
        email=_t(emit, "email"),
    )

    n.base_calculo = _d(inf, "valores/vBC")
    n.aliquota = _d(inf, "valores/pAliqAplic")
    n.iss = _d(inf, "valores/vISSQN")
    n.total_retido = _d(inf, "valores/vTotalRet")
    n.valor_liquido = _d(inf, "valores/vLiq")

    ibs = inf.find(_q("IBSCBS"))
    if ibs is not None:
        n.ibscbs_local_incidencia = _t(ibs, "xLocalidadeIncid")
        n.ibscbs_base = _d(ibs, "valores/vBC")
        n.ibs_uf_aliquota = _d(ibs, "valores/uf/pAliqEfetUF") or _d(ibs, "valores/uf/pIBSUF")
        n.ibs_mun_aliquota = _d(ibs, "valores/mun/pAliqEfetMun") or _d(ibs, "valores/mun/pIBSMun")
        n.cbs_aliquota = _d(ibs, "valores/fed/pAliqEfetCBS") or _d(ibs, "valores/fed/pCBS")
        n.total_nf = _d(ibs, "totCIBS/vTotNF")
        n.ibs_total = _d(ibs, "totCIBS/gIBS/vIBSTot")
        n.ibs_uf = _d(ibs, "totCIBS/gIBS/gIBSUFTot/vIBSUF")
        n.ibs_mun = _d(ibs, "totCIBS/gIBS/gIBSMunTot/vIBSMun")
        n.cbs = _d(ibs, "totCIBS/gCBS/vCBS")

    if dps is not None:
        n.ambiente = _t(dps, "tpAmb")
        n.emitida_em = _data_hora(_t(dps, "dhEmi"))
        n.competencia = _data(_t(dps, "dCompet"))
        n.serie_dps = _t(dps, "serie")
        n.numero_dps = _t(dps, "nDPS")
        n.chave_substituida = _t(dps, "subst/chSubstda")
        prest = dps.find(_q("prest"))
        n.regime = _t(prest, "regTrib/opSimpNac")
        n.reg_ap_trib_sn = _t(prest, "regTrib/regApTribSN")
        n.reg_esp_trib = _t(prest, "regTrib/regEspTrib")
        if not n.emitente.fone:
            n.emitente.fone = _t(prest, "fone")
        if not n.emitente.email:
            n.emitente.email = _t(prest, "email")
        n.tomador = _pessoa_dps(dps.find(_q("toma")))
        n.intermediario = _pessoa_dps(dps.find(_q("interm")))
        n.servico_codigo = _t(dps, "serv/cServ/cTribNac")
        n.servico_nbs = _t(dps, "serv/cServ/cNBS")
        n.descricao = _t(dps, "serv/cServ/xDescServ")
        n.informacoes = _t(dps, "serv/infoCompl/xInfComp")
        n.valor_servico = _d(dps, "valores/vServPrest/vServ")
        n.desconto_incondicionado = _d(dps, "valores/vDescCondIncond/vDescIncond")
        n.desconto_condicionado = _d(dps, "valores/vDescCondIncond/vDescCond")
        n.trib_issqn = _t(dps, "valores/trib/tribMun/tribISSQN")
        n.retencao_iss = _t(dps, "valores/trib/tribMun/tpRetISSQN")
        if n.aliquota is None:
            n.aliquota = _d(dps, "valores/trib/tribMun/pAliq")
        n.ret_cp = _d(dps, "valores/trib/tribFed/vRetCP")
        n.ret_irrf = _d(dps, "valores/trib/tribFed/vRetIRRF")
        n.ret_csll = _d(dps, "valores/trib/tribFed/vRetCSLL")
        n.perc_tributos_sn = _d(dps, "valores/trib/totTrib/pTotTribSN")
        n.cst = _t(dps, "IBSCBS/valores/trib/CST")
        n.cclass = _t(dps, "IBSCBS/valores/trib/cClassTrib")
        n.ind_op = _t(dps, "IBSCBS/cIndOp")
    return n
