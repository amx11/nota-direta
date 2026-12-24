"""DPS (Declaração de Prestação de Serviços): os dados da nota, a conferência
antes do envio e a montagem do XML no leiaute 1.02 do Sistema Nacional NFS-e.

Fonte das regras: ANEXO I (SEFIN/ADN - DPS/NFS-e) v1.02, abas "LEIAUTE" e "RN",
e os esquemas XSD v1.02 de 08/12/2026 (em notadireta/dados/xsd). Os códigos
E0000 citados são os das rejeições que cada conferência evita.

Atende emitente prestador (tpEmit = 1): MEI, ME/EPP do Simples Nacional e
empresa fora do Simples (lucro presumido ou real, opSimpNac = 1).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from . import marca, reforma, tabelas, xmlu
from .documentos import (
    limpa_documento,
    so_digitos,
    tipo_documento,
    valida_cep,
    valida_email,
    valor_xml,
)

NS = "http://www.sped.fazenda.gov.br/nfse"
VERSAO_LEIAUTE = "1.02"
XSD_DPS = Path(__file__).resolve().parent / "dados" / "xsd" / "DPS_v1.02.xsd"

MEI = "MEI"
SIMPLES = "SIMPLES"
NORMAL = "NORMAL"            # lucro presumido
REAL = "REAL"                # lucro real
FORA_DO_SIMPLES = (NORMAL, REAL)
REGIMES = {MEI: "2", SIMPLES: "3", NORMAL: "1", REAL: "1"}  # valor do campo opSimpNac

# A partir desta competência o grupo IBS/CBS é obrigatório (regra E0855).
INICIO_IBSCBS = dt.date(2026, 10, 1)

# Locais de incidência do IBS/CBS (coluna NFSeLocIncidIBS do Anexo VII) que
# obrigam a identificar o tomador com endereço (regras E0239 e E0243).
_INCIDE_NO_TOMADOR = ("tomador", "adquirente", "destinat")


@dataclass
class Endereco:
    cep: str = ""
    logradouro: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    municipio: str = ""  # código IBGE de 7 dígitos

    def vazio(self) -> bool:
        return not any((self.cep, self.logradouro, self.numero, self.bairro, self.municipio))


@dataclass
class Emitente:
    documento: str = ""          # CNPJ (ou CPF) de quem presta o serviço
    nome: str = ""
    regime: str = MEI            # MEI, SIMPLES, NORMAL (lucro presumido) ou REAL (lucro real)
    municipio: str = ""          # código IBGE do município do cadastro (cLocEmi)
    inscricao_municipal: str = ""
    fone: str = ""
    email: str = ""
    serie: str = "1"             # 1 a 49999: faixa do aplicativo próprio (E0010)
    reg_ap_trib_sn: str = "1"    # ME/EPP: 1 = tributos federais e ISS pelo Simples
    reg_ap_ibscbs_sn: str = "1"  # ME/EPP no leiaute novo: 1 = IBS e CBS pelo Simples
    endereco: Endereco = field(default_factory=Endereco)  # só para o documento impresso
    # Fora do Simples (lucro presumido ou real): alíquotas da empresa, em %
    aliq_iss: Decimal | None = None
    aliq_pis: Decimal | None = None
    aliq_cofins: Decimal | None = None


@dataclass
class Tomador:
    documento: str = ""          # CPF ou CNPJ; vazio = consumidor não identificado
    nome: str = ""
    inscricao_municipal: str = ""
    fone: str = ""
    email: str = ""
    endereco: Endereco = field(default_factory=Endereco)

    def identificado(self) -> bool:
        return bool(self.documento.strip())


@dataclass
class Obra:
    """Serviços de construção (ex.: 07.02): identificação da obra."""
    codigo_obra: str = ""        # CNO/CEI
    cib: str = ""                # Cadastro Imobiliário Brasileiro (8 posições)
    inscricao_imobiliaria: str = ""
    endereco: Endereco = field(default_factory=Endereco)


@dataclass
class Evento:
    """Serviços ligados a eventos (ex.: 12.xx): identificação do evento."""
    nome: str = ""
    inicio: dt.date | None = None
    fim: dt.date | None = None
    endereco: Endereco = field(default_factory=Endereco)


@dataclass
class Servico:
    codigo: str = ""             # código de tributação nacional, 6 dígitos
    descricao: str = ""          # o que foi feito (até 2000 caracteres)
    nbs: str = ""                # código NBS, 9 dígitos
    municipio_prestacao: str = ""  # código IBGE; vazio = município do emitente
    codigo_municipal: str = ""   # cTribMun (3 dígitos); MEI não informa
    codigo_interno: str = ""
    ativ_sn: str = ""            # código da atividade do Simples (leiaute novo)
    informacoes: str = ""        # informações complementares
    obra: Obra | None = None
    evento: Evento | None = None


@dataclass
class Tributacao:
    trib_issqn: str = "1"        # 1 tributável, 2 imunidade, 3 exportação, 4 não incidência
    imunidade: str = ""          # tipo de imunidade quando trib_issqn = 2
    retencao_iss: str = "1"      # 1 não retido, 2 retido pelo tomador, 3 pelo intermediário
    aliquota_iss: Decimal | None = None      # % do ISS, só quando retido (ME/EPP)
    ret_cp: Decimal | None = None            # contribuição previdenciária retida
    ret_irrf: Decimal | None = None
    ret_csll: Decimal | None = None
    desconto_incondicionado: Decimal | None = None
    desconto_condicionado: Decimal | None = None
    perc_tributos_sn: Decimal | None = None  # % aproximado dos tributos do Simples (ME/EPP)
    # Fora do Simples (lucro presumido ou real)
    aliq_pis: Decimal | None = None          # % do PIS de apuração própria; com a da COFINS, abre o grupo piscofins
    aliq_cofins: Decimal | None = None
    pis_cofins_retidos: bool = False         # o cliente reteve PIS e COFINS
    perc_trib_fed: Decimal | None = None     # % aproximado dos tributos federais (Lei 12.741/2012)
    perc_trib_mun: Decimal | None = None     # % aproximado dos tributos municipais
    # Reforma tributária (IBS e CBS)
    ind_final: str = "0"         # 1 = uso ou consumo pessoal (art. 57 da LC 214)
    ind_op: str = ""             # código indicador da operação (cIndOp)
    cst: str = "000"
    cclass: str = "000001"


@dataclass
class Substituicao:
    chave: str = ""              # chave da nota que será substituída
    motivo: str = "99"
    texto: str = ""


@dataclass
class Nota:
    emitente: Emitente = field(default_factory=Emitente)
    tomador: Tomador = field(default_factory=Tomador)
    servico: Servico = field(default_factory=Servico)
    trib: Tributacao = field(default_factory=Tributacao)
    valor: Decimal = Decimal("0")
    numero: int = 0              # número da DPS (sequencial por série)
    competencia: dt.date | None = None
    emissao: dt.datetime | None = None
    ambiente: str = "2"          # 1 produção, 2 homologação (produção restrita)
    substitui: Substituicao | None = None


@dataclass
class Problema:
    campo: str      # onde corrigir, em palavras da tela
    texto: str      # o que está errado e como resolver
    regra: str = ""  # código da rejeição evitada, quando há
    aviso: bool = False  # True = não impede o envio

    def __str__(self) -> str:
        return f"{self.campo}: {self.texto}"


@dataclass
class Leiaute:
    """O que muda entre versões do leiaute publicadas pelo governo."""
    versao: str = VERSAO_LEIAUTE
    # Release 4 da NT 009 (prevista para 24/12/2026): campos novos do Simples
    # Nacional (regApIBSCBSSN e cAtvSN). Só ligar depois de o XSD novo ser publicado.
    simples_r4: bool = False


# --- Identificadores ------------------------------------------------------------

def id_dps(municipio: str, documento: str, serie: str, numero: int) -> str:
    """'DPS' + município (7) + tipo de inscrição (1) + inscrição (14) + série (5) + número (15)."""
    doc = limpa_documento(documento)
    tipo = "1" if tipo_documento(documento) == "CPF" else "2"
    return f"DPS{municipio}{tipo}{doc.zfill(14)}{str(serie).zfill(5)}{int(numero):015d}"


def formata_data_hora(momento: dt.datetime) -> str:
    """AAAA-MM-DDThh:mm:ss-03:00 (o esquema exige o deslocamento do fuso)."""
    if momento.tzinfo is None:
        momento = momento.astimezone()
    texto = momento.replace(microsecond=0).isoformat()
    return texto


def agora_para_emissao() -> dt.datetime:
    """Hora local com fuso, um minuto atrás.

    O governo rejeita DPS com hora de emissão à frente do relógio dele (E0008);
    relógio de computador adiantado em alguns segundos é comum.
    """
    return (dt.datetime.now().astimezone() - dt.timedelta(seconds=60)).replace(microsecond=0)


# --- Conferência antes do envio ----------------------------------------------------

def _confere_endereco(e: Endereco, onde: str, problemas: list[Problema]) -> None:
    if not valida_cep(e.cep):
        problemas.append(Problema(f"{onde}: CEP", "Informe o CEP com 8 dígitos."))
    if not e.logradouro.strip():
        problemas.append(Problema(f"{onde}: rua", "Informe a rua (logradouro)."))
    if not e.numero.strip():
        problemas.append(Problema(f"{onde}: número", "Informe o número. Se não houver, escreva S/N."))
    if not e.bairro.strip():
        problemas.append(Problema(f"{onde}: bairro", "Informe o bairro."))
    if not tabelas.municipio(e.municipio):
        problemas.append(Problema(f"{onde}: cidade", "Escolha a cidade na lista.", "E0238"))


def exige_tomador_com_endereco(nota: Nota) -> str:
    """Devolve o motivo quando a nota só é aceita com o tomador identificado e
    com endereço; vazio quando não há essa exigência."""
    if tipo_documento(nota.tomador.documento) == "CNPJ":
        return "cliente com CNPJ sempre leva endereço (regra E0235)"
    if nota.trib.retencao_iss == "2":
        return "ISS retido pelo cliente (regras E0204 e E0237)"
    if tabelas.incidencia_iss(nota.servico.codigo) == "ET":
        return "o ISS deste serviço é devido na cidade do cliente (regra E0241)"
    if nota.competencia and nota.competencia >= INICIO_IBSCBS and nota.trib.ind_op:
        info = tabelas.indops().get(nota.trib.ind_op)
        if info and any(p in tabelas.sem_acento(info["incidencia"]) for p in _INCIDE_NO_TOMADOR):
            return "o IBS/CBS deste tipo de operação é devido na cidade do cliente (regra E0239)"
    return ""


def validar(nota: Nota, leiaute: Leiaute | None = None) -> list[Problema]:
    """Confere a nota antes de montar o XML. Lista vazia = pode enviar.

    Itens com aviso=True informam sem impedir.
    """
    leiaute = leiaute or Leiaute()
    p: list[Problema] = []
    em, to, sv, tr = nota.emitente, nota.tomador, nota.servico, nota.trib

    # Emitente
    tipo_emit = tipo_documento(em.documento)
    if not tipo_emit:
        p.append(Problema("Minha empresa: CNPJ", "O CNPJ do emitente está em branco ou inválido.", "E0080"))
    if em.regime not in REGIMES:
        p.append(Problema("Minha empresa: regime", "Escolha o regime da empresa: MEI, Simples Nacional ou Lucro Presumido."))
    if em.regime == MEI and tipo_emit == "CPF":
        p.append(Problema("Minha empresa: CNPJ", "MEI emite com o CNPJ, não com o CPF."))
    if not tabelas.municipio(em.municipio):
        p.append(Problema("Minha empresa: cidade", "Escolha a cidade do cadastro do CNPJ.", "E0037"))
    if not re.fullmatch(r"[0-9]{1,5}", em.serie or "") or not (1 <= int(em.serie) <= 49999):
        p.append(Problema("Minha empresa: série", "A série deve ficar entre 1 e 49999.", "E0010"))
    if nota.numero < 1:
        p.append(Problema("Número da nota", "O número da DPS deve ser 1 ou maior."))
    if em.email and not valida_email(em.email):
        p.append(Problema("Minha empresa: e-mail", "O e-mail não parece válido.", "E0148"))
    if em.regime == SIMPLES and em.reg_ap_trib_sn not in ("1", "2", "3"):
        p.append(Problema("Minha empresa: apuração", "Informe como os tributos são apurados no Simples.", "E0166"))

    # Datas
    if nota.competencia is None:
        p.append(Problema("Data do serviço", "Informe a data em que o serviço foi prestado."))
    elif nota.emissao is not None and nota.competencia > nota.emissao.date():
        p.append(Problema("Data do serviço", "A data do serviço não pode ser depois de hoje.", "E0015"))

    # Serviço
    if not tabelas.servico(sv.codigo):
        p.append(Problema("Serviço: código", "Escolha o serviço na lista nacional.", "E0310"))
    elif sv.codigo.startswith("99") and sv.codigo != "990101":
        p.append(Problema("Serviço: código", "Os códigos 99.02 a 99.05 (locação, condomínio) ainda não são atendidos.", "E0309"))
    desc = sv.descricao.strip()
    if not desc:
        p.append(Problema("Serviço: descrição", "Descreva o serviço prestado."))
    elif len(desc) > 2000:
        p.append(Problema("Serviço: descrição", f"A descrição tem {len(desc)} caracteres; o limite é 2000."))
    local = sv.municipio_prestacao or em.municipio
    if not tabelas.municipio(local):
        p.append(Problema("Serviço: cidade", "Escolha a cidade onde o serviço foi prestado.", "E0302"))
    if sv.codigo_municipal:
        if em.regime == MEI:
            p.append(Problema("Serviço: código municipal", "MEI não informa código de tributação municipal.", "E0313"))
        elif not re.fullmatch(r"[0-9]{3}", sv.codigo_municipal) or sv.codigo_municipal == "000":
            p.append(Problema("Serviço: código municipal", "O código municipal tem 3 dígitos e não pode ser 000.", "E0315"))
    if sv.codigo_interno and not re.fullmatch(r"[a-zA-Z0-9]{1,20}", sv.codigo_interno):
        p.append(Problema("Serviço: código interno", "Use só letras e números, até 20 caracteres."))
    if len(sv.informacoes) > 2000:
        p.append(Problema("Serviço: observações", "As observações passam de 2000 caracteres."))
    grupo = tabelas.grupo_exigido(sv.codigo)
    if grupo == "obra":
        if sv.obra is None or not (sv.obra.codigo_obra.strip() or sv.obra.cib.strip() or not sv.obra.endereco.vazio()):
            p.append(Problema("Serviço: obra", "Este serviço exige a identificação da obra: código da obra (CNO), CIB ou o endereço."))
        elif sv.obra.cib and len(sv.obra.cib.strip()) != 8:
            p.append(Problema("Serviço: obra", "O CIB tem 8 posições."))
        elif not (sv.obra.codigo_obra.strip() or sv.obra.cib.strip()):
            _confere_endereco(sv.obra.endereco, "Obra", p)
    elif grupo == "atvEvento":
        ev = sv.evento
        if ev is None or not ev.nome.strip() or ev.inicio is None or ev.fim is None:
            p.append(Problema("Serviço: evento", "Este serviço exige o nome do evento e as datas de início e fim."))
        else:
            if ev.fim < ev.inicio:
                p.append(Problema("Serviço: evento", "A data de fim do evento é anterior à de início."))
            _confere_endereco(ev.endereco, "Evento", p)

    # Valores
    if nota.valor <= 0:
        p.append(Problema("Valor", "Informe o valor do serviço."))
    di = tr.desconto_incondicionado or Decimal("0")
    dc = tr.desconto_condicionado or Decimal("0")
    if di < 0 or dc < 0:
        p.append(Problema("Desconto", "O desconto não pode ser negativo."))
    if di and di >= nota.valor:
        p.append(Problema("Desconto", "O desconto incondicionado deve ser menor que o valor do serviço.", "E0431"))
    retido = sum((v or Decimal("0")) for v in (tr.ret_cp, tr.ret_irrf, tr.ret_csll))
    if nota.valor > 0 and di + dc + retido > nota.valor:
        p.append(Problema("Valor", "Descontos e retenções somados passam do valor do serviço.", "E0428"))

    # ISS
    if tr.trib_issqn not in ("1", "2", "3", "4"):
        p.append(Problema("ISS", "Situação do ISS inválida."))
    if tr.trib_issqn == "2" and tr.imunidade not in ("0", "1", "2", "3", "4", "5"):
        p.append(Problema("ISS", "Informe o tipo de imunidade.", "E0592"))
    if tr.trib_issqn == "3":
        p.append(Problema("ISS", "Exportação de serviço ainda não é atendida nesta versão."))
    if tr.retencao_iss not in ("1", "2", "3"):
        p.append(Problema("ISS retido", "Opção de retenção inválida."))
    if tr.retencao_iss == "3":
        p.append(Problema("ISS retido", "Retenção pelo intermediário ainda não é atendida nesta versão."))
    if tr.trib_issqn != "1" and tr.retencao_iss != "1":
        p.append(Problema("ISS retido", "Não há retenção quando o serviço é imune ou sem incidência.", "E0580"))
    tem_retencao_federal = any(v for v in (tr.ret_cp, tr.ret_irrf, tr.ret_csll))
    if em.regime == MEI:
        if tr.retencao_iss != "1":
            p.append(Problema("ISS retido", "Nota de MEI não tem ISS retido.", "E0583"))
        if tr.aliquota_iss is not None:
            p.append(Problema("Alíquota do ISS", "MEI não informa alíquota.", "E0600"))
        if tem_retencao_federal:
            p.append(Problema("Retenções", "MEI não informa tributos federais retidos.", "E0676"))
        if tr.perc_tributos_sn is not None:
            p.append(Problema("Tributos aproximados", "MEI não informa percentual de tributos.", "E0710"))
    elif em.regime == SIMPLES:
        if tr.perc_tributos_sn is None:
            p.append(Problema("Tributos aproximados", "Informe o percentual aproximado dos tributos do Simples (pode ser calculado pelo faturamento)."))
        elif not (Decimal("0") <= tr.perc_tributos_sn < Decimal("100")):
            p.append(Problema("Tributos aproximados", "O percentual deve ficar entre 0 e 99,99."))
        if em.reg_ap_trib_sn == "1":
            if tr.retencao_iss == "1" and tr.aliquota_iss is not None:
                p.append(Problema("Alíquota do ISS", "Sem retenção, a alíquota não é informada: o ISS vai no Simples.", "E0625"))
            if tr.retencao_iss != "1":
                if tr.aliquota_iss is None:
                    p.append(Problema("Alíquota do ISS", "Com ISS retido, informe a alíquota efetiva do ISS no Simples.", "E0621"))
                elif not (Decimal("0") < tr.aliquota_iss <= Decimal("5")):
                    p.append(Problema("Alíquota do ISS", "A alíquota do ISS vai até 5%.", "E0595"))
        else:
            p.append(Problema(
                "Minha empresa: apuração",
                "Empresa do Simples que recolhe o ISS fora do Simples (acima do sublimite) ainda não é atendida.",
            ))
    elif em.regime in FORA_DO_SIMPLES:
        # Fora do Simples: o total de tributos vai em percentuais (pTotTrib). Nem o
        # indicador "não informar" nem o percentual do Simples são aceitos (E0713).
        if tr.perc_tributos_sn is not None:
            p.append(Problema("Tributos aproximados", "Fora do Simples, o percentual do Simples não é informado.", "E0713"))
        for nome, v in (("federais", tr.perc_trib_fed), ("municipais", tr.perc_trib_mun)):
            if v is None:
                p.append(Problema("Tributos aproximados", f"Informe o percentual aproximado dos tributos {nome}: preencha as alíquotas em Minha empresa.", "E0713"))
            elif not (Decimal("0") <= v <= Decimal("100")):
                p.append(Problema("Tributos aproximados", f"O percentual dos tributos {nome} deve ficar entre 0 e 100."))
        if tr.aliquota_iss is not None:
            if tr.trib_issqn != "1":
                p.append(Problema("Alíquota do ISS", "Serviço imune ou sem incidência não leva alíquota.", "E0602"))
            elif not (Decimal("0") < tr.aliquota_iss <= Decimal("5")):
                p.append(Problema("Alíquota do ISS", "A alíquota do ISS vai até 5%.", "E0595"))
        if tr.pis_cofins_retidos and not reforma.tem_pis_cofins(nota.competencia):
            p.append(Problema("PIS e COFINS", "O PIS e a COFINS deixaram de existir em 01/01/2027: desmarque a retenção de PIS e COFINS."))
        if (tr.aliq_pis is None) != (tr.aliq_cofins is None):
            p.append(Problema("PIS e COFINS", "Informe as duas alíquotas, do PIS e da COFINS, ou nenhuma."))
        for nome, v, regra in (("do PIS", tr.aliq_pis, "E0686"), ("da COFINS", tr.aliq_cofins, "E0692")):
            if v is not None and not (Decimal("0") <= v < Decimal("100")):
                p.append(Problema("PIS e COFINS", f"A alíquota {nome} deve ficar entre 0 e 99,99.", regra))
        if tr.pis_cofins_retidos and reforma.tem_pis_cofins(nota.competencia) and (tr.aliq_pis is None or tr.aliq_cofins is None):
            p.append(Problema("PIS e COFINS", "Para marcar PIS e COFINS retidos, preencha as alíquotas em Minha empresa."))

    # Reforma tributária: IBS e CBS
    ibscbs = nota.competencia is not None and nota.competencia >= INICIO_IBSCBS
    if ibscbs:
        if not re.fullmatch(r"[0-9]{9}", sv.nbs or ""):
            p.append(Problema("Serviço: NBS", "Escolha o código NBS do serviço (obrigatório desde 01/10/2026).", "E0322"))
        elif sv.nbs not in tabelas.nbs():
            p.append(Problema("Serviço: NBS", "O código NBS não existe na tabela oficial.", "E0316"))
        if not re.fullmatch(r"[0-9]{3}", tr.cst or "") or not re.fullmatch(r"[0-9]{6}", tr.cclass or ""):
            p.append(Problema("IBS/CBS: classificação", "Informe a situação (CST) e a classificação tributária."))
        elif tr.cclass[:3] != tr.cst:
            p.append(Problema("IBS/CBS: classificação", "Os 3 primeiros dígitos da classificação devem ser iguais ao CST.", "E0959"))
        info = tabelas.indops().get(tr.ind_op or "")
        if not info:
            p.append(Problema("IBS/CBS: tipo de operação", "Escolha o código indicador da operação.", "E0860"))
        elif not info["nfse"]:
            p.append(Problema("IBS/CBS: tipo de operação", "Este código não vale para nota de serviço.", "E0901"))
        elif tr.ind_op not in tabelas.indops_do_servico(sv.codigo) and tabelas.indops_do_servico(sv.codigo):
            p.append(Problema(
                "IBS/CBS: tipo de operação",
                "O código escolhido não é o indicado pela tabela oficial para este serviço.", aviso=True,
            ))
        if tr.ind_final not in ("", "0", "1"):
            p.append(Problema("IBS/CBS: consumo pessoal", "Valor inválido."))
    if leiaute.simples_r4 and em.regime == SIMPLES:
        if em.reg_ap_ibscbs_sn not in ("1", "2", "3"):
            p.append(Problema("Minha empresa: IBS/CBS", "Informe como o IBS e a CBS são apurados."))
        if not re.fullmatch(r"[0-9]{1,2}", sv.ativ_sn or ""):
            p.append(Problema("Serviço: atividade do Simples", "Escolha a atividade do Simples Nacional deste serviço."))

    # Tomador
    tipo_tom = tipo_documento(to.documento)
    if to.documento.strip() and not tipo_tom:
        p.append(Problema("Cliente: CPF/CNPJ", "O CPF ou CNPJ do cliente é inválido.", "E0188"))
    if tipo_tom:
        if limpa_documento(to.documento) == limpa_documento(em.documento):
            p.append(Problema("Cliente: CPF/CNPJ", "O cliente não pode ser a própria empresa.", "E0202"))
        if not to.nome.strip():
            p.append(Problema("Cliente: nome", "Informe o nome do cliente.", "E0233"))
        elif len(to.nome.strip()) > 300:
            p.append(Problema("Cliente: nome", "O nome passa de 300 caracteres."))
    if to.email and not valida_email(to.email):
        p.append(Problema("Cliente: e-mail", "O e-mail do cliente não parece válido.", "E0247"))
    if to.fone and not (6 <= len(so_digitos(to.fone)) <= 20):
        p.append(Problema("Cliente: telefone", "O telefone deve ter DDD e número."))
    motivo = exige_tomador_com_endereco(nota)
    if motivo and not tipo_tom:
        p.append(Problema("Cliente", f"Identifique o cliente com CPF ou CNPJ e endereço: {motivo}."))
    elif tipo_tom and (motivo or not to.endereco.vazio()):
        _confere_endereco(to.endereco, "Cliente", p)

    # Substituição
    if nota.substitui is not None:
        if not re.fullmatch(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]", nota.substitui.chave or ""):
            p.append(Problema("Substituição", "A chave da nota a substituir tem 50 posições."))
        if nota.substitui.motivo == "99" and len(nota.substitui.texto.strip()) < 15:
            p.append(Problema("Substituição", "Descreva o motivo com pelo menos 15 caracteres."))
    return p


def impeditivos(problemas: list[Problema]) -> list[Problema]:
    return [x for x in problemas if not x.aviso]


# --- Montagem do XML ------------------------------------------------------------------

def _el(pai, nome: str, texto: str | None = None):
    return xmlu.sub(pai, NS, nome, texto)


def _texto(valor: str, limite: int) -> str:
    """Tira espaços das pontas e caracteres de controle; corta no limite do campo."""
    limpo = "".join(c for c in (valor or "") if c in "\n" or ord(c) >= 32).strip()
    return limpo[:limite]


def _linha(valor: str, limite: int) -> str:
    return _texto(" ".join((valor or "").split()), limite)


def tipo_retencao_pis_cofins(tr: Tributacao) -> str:
    """Código do campo tpRetPisCofins (tabela do esquema 1.02), a partir do que foi retido."""
    csll = bool(tr.ret_csll)
    if tr.pis_cofins_retidos:
        return "3" if csll else "4"   # 3 = PIS/COFINS/CSLL retidos; 4 = PIS/COFINS retidos, CSLL não
    return "8" if csll else "0"       # 8 = só a CSLL retida; 0 = nada retido


def _percentual(valor: Decimal) -> str:
    return "0" if valor == 0 else f"{valor:.2f}"


def _monta_endereco(pai, e: Endereco, simples: bool = False) -> None:
    """Endereço nacional. `simples` = variante de obra/evento, que leva só o CEP."""
    if simples:
        _el(pai, "CEP", so_digitos(e.cep))
    else:
        nac = _el(pai, "endNac")
        _el(nac, "cMun", e.municipio)
        _el(nac, "CEP", so_digitos(e.cep))
    _el(pai, "xLgr", _linha(e.logradouro, 255))
    _el(pai, "nro", _linha(e.numero, 60))
    if e.complemento.strip():
        _el(pai, "xCpl", _linha(e.complemento, 156))
    _el(pai, "xBairro", _linha(e.bairro, 60))


def montar(nota: Nota, leiaute: Leiaute | None = None):
    """Monta a DPS (sem assinatura) na ordem exigida pelo esquema."""
    leiaute = leiaute or Leiaute()
    em, to, sv, tr = nota.emitente, nota.tomador, nota.servico, nota.trib
    emissao = nota.emissao or agora_para_emissao()
    competencia = nota.competencia or emissao.date()

    raiz = xmlu.E(NS, "DPS", versao=leiaute.versao)
    inf = _el(raiz, "infDPS")
    inf.set("Id", id_dps(em.municipio, em.documento, em.serie, nota.numero))
    _el(inf, "tpAmb", nota.ambiente)
    _el(inf, "dhEmi", formata_data_hora(emissao))
    _el(inf, "verAplic", marca.VER_APLIC)
    _el(inf, "serie", str(int(em.serie)))
    _el(inf, "nDPS", str(int(nota.numero)))
    _el(inf, "dCompet", competencia.isoformat())
    _el(inf, "tpEmit", "1")
    _el(inf, "finNFSe", "0")
    _el(inf, "cLocEmi", em.municipio)

    if nota.substitui is not None:
        s = _el(inf, "subst")
        _el(s, "chSubstda", nota.substitui.chave)
        _el(s, "cMotivo", nota.substitui.motivo)
        if nota.substitui.texto.strip():
            _el(s, "xMotivo", _linha(nota.substitui.texto, 255))

    # Prestador. Nome e endereço não vão: o governo usa os do cadastro (E0121).
    prest = _el(inf, "prest")
    _el(prest, tipo_documento(em.documento) or "CNPJ", limpa_documento(em.documento))
    if em.inscricao_municipal.strip():
        _el(prest, "IM", _linha(em.inscricao_municipal, 15))
    if so_digitos(em.fone):
        _el(prest, "fone", so_digitos(em.fone)[:20])
    if em.email.strip():
        _el(prest, "email", _linha(em.email, 80))
    reg = _el(prest, "regTrib")
    _el(reg, "opSimpNac", REGIMES[em.regime])
    if em.regime == SIMPLES:
        _el(reg, "regApTribSN", em.reg_ap_trib_sn)
        if leiaute.simples_r4:
            _el(reg, "regApIBSCBSSN", em.reg_ap_ibscbs_sn)
    _el(reg, "regEspTrib", "0")

    # Tomador
    if to.identificado():
        t = _el(inf, "toma")
        _el(t, tipo_documento(to.documento), limpa_documento(to.documento))
        if to.inscricao_municipal.strip():
            _el(t, "IM", _linha(to.inscricao_municipal, 15))
        _el(t, "xNome", _linha(to.nome, 300))
        if not to.endereco.vazio():
            _monta_endereco(_el(t, "end"), to.endereco)
        if so_digitos(to.fone):
            _el(t, "fone", so_digitos(to.fone)[:20])
        if to.email.strip():
            _el(t, "email", _linha(to.email, 80))
    _el(inf, "indDest", "0")  # o destinatário do serviço é o próprio tomador

    # Serviço
    serv = _el(inf, "serv")
    _el(_el(serv, "locPrest"), "cLocPrestacao", sv.municipio_prestacao or em.municipio)
    cs = _el(serv, "cServ")
    _el(cs, "cTribNac", sv.codigo)
    if sv.codigo_municipal and em.regime != MEI:
        _el(cs, "cTribMun", sv.codigo_municipal)
    ibscbs = competencia >= INICIO_IBSCBS
    if sv.nbs:
        _el(cs, "cNBS", sv.nbs)
    if leiaute.simples_r4 and em.regime == SIMPLES and sv.ativ_sn:
        _el(cs, "cAtvSN", sv.ativ_sn.zfill(2))
    if sv.codigo_interno:
        _el(cs, "cIntContrib", sv.codigo_interno)
    _el(cs, "xDescServ", _texto(sv.descricao, 2000))
    if sv.obra is not None and tabelas.grupo_exigido(sv.codigo) == "obra":
        o = _el(serv, "obra")
        if sv.obra.inscricao_imobiliaria.strip():
            _el(o, "inscImobFisc", _linha(sv.obra.inscricao_imobiliaria, 30))
        if sv.obra.codigo_obra.strip():
            _el(o, "cObra", _linha(sv.obra.codigo_obra, 30))
        elif sv.obra.cib.strip():
            _el(o, "cCIB", sv.obra.cib.strip())
        else:
            _monta_endereco(_el(o, "end"), sv.obra.endereco, simples=True)
    if sv.evento is not None and tabelas.grupo_exigido(sv.codigo) == "atvEvento":
        ev = _el(serv, "atvEvento")
        _el(ev, "xNome", _linha(sv.evento.nome, 255))
        _el(ev, "dtIni", sv.evento.inicio.isoformat())
        _el(ev, "dtFim", sv.evento.fim.isoformat())
        _monta_endereco(_el(ev, "end"), sv.evento.endereco, simples=True)
    if sv.informacoes.strip():
        _el(_el(serv, "infoCompl"), "xInfComp", _texto(sv.informacoes, 2000))

    # Valores
    val = _el(inf, "valores")
    _el(_el(val, "vServPrest"), "vServ", valor_xml(nota.valor))
    if tr.desconto_incondicionado or tr.desconto_condicionado:
        d = _el(val, "vDescCondIncond")
        if tr.desconto_incondicionado:
            _el(d, "vDescIncond", valor_xml(tr.desconto_incondicionado))
        if tr.desconto_condicionado:
            _el(d, "vDescCond", valor_xml(tr.desconto_condicionado))
    trib = _el(val, "trib")
    mun = _el(trib, "tribMun")
    _el(mun, "tribISSQN", tr.trib_issqn)
    if tr.trib_issqn == "2":
        _el(mun, "tpImunidade", tr.imunidade)
    _el(mun, "tpRetISSQN", tr.retencao_iss)
    if tr.aliquota_iss is not None and em.regime != MEI:
        _el(mun, "pAliq", f"{tr.aliquota_iss:.2f}")
    # PIS e COFINS só existem até a competência de dezembro de 2026 (ver notadireta/reforma.py).
    piscofins = (
        em.regime in FORA_DO_SIMPLES and tr.aliq_pis is not None and tr.aliq_cofins is not None
        and reforma.tem_pis_cofins(competencia)
    )
    if em.regime != MEI and (piscofins or any(v for v in (tr.ret_cp, tr.ret_irrf, tr.ret_csll))):
        fed = _el(trib, "tribFed")
        if piscofins:
            # Apuração própria: base = valor do serviço menos o desconto incondicionado;
            # o valor de cada contribuição tem de bater com base x alíquota (E0694, E0696).
            base = nota.valor - (tr.desconto_incondicionado or Decimal("0"))
            pc = _el(fed, "piscofins")
            _el(pc, "CST", "01")
            _el(pc, "vBCPisCofins", valor_xml(base))
            _el(pc, "pAliqPis", f"{tr.aliq_pis:.2f}")
            _el(pc, "pAliqCofins", f"{tr.aliq_cofins:.2f}")
            _el(pc, "vPis", valor_xml(base * tr.aliq_pis / 100))
            _el(pc, "vCofins", valor_xml(base * tr.aliq_cofins / 100))
            _el(pc, "tpRetPisCofins", tipo_retencao_pis_cofins(tr))
        if tr.ret_cp:
            _el(fed, "vRetCP", valor_xml(tr.ret_cp))
        if tr.ret_irrf:
            _el(fed, "vRetIRRF", valor_xml(tr.ret_irrf))
        if tr.ret_csll:
            _el(fed, "vRetCSLL", valor_xml(tr.ret_csll))
    tot = _el(trib, "totTrib")
    if em.regime == SIMPLES:
        _el(tot, "pTotTribSN", _percentual(tr.perc_tributos_sn or Decimal("0")))
    elif em.regime in FORA_DO_SIMPLES:
        pt = _el(tot, "pTotTrib")
        _el(pt, "pTotTribFed", f"{tr.perc_trib_fed or Decimal('0'):.2f}")
        _el(pt, "pTotTribEst", "0.00")
        _el(pt, "pTotTribMun", f"{tr.perc_trib_mun or Decimal('0'):.2f}")
    else:
        _el(tot, "indTotTrib", "0")

    # IBS e CBS: o emitente classifica a operação; quem calcula é a Sefin Nacional.
    if ibscbs:
        g = _el(inf, "IBSCBS")
        if tr.ind_final in ("0", "1"):
            _el(g, "indFinal", tr.ind_final)
        if tr.ind_op:
            _el(g, "cIndOp", tr.ind_op)
        gt = _el(_el(g, "valores"), "trib")
        _el(gt, "CST", tr.cst)
        _el(gt, "cClassTrib", tr.cclass)
    return raiz


# --- Esquema e serialização ---------------------------------------------------------

@lru_cache(maxsize=4)
def _esquema(caminho: str):
    """Validador do XSD oficial: a lxml quando existe (computador); senão o
    pacote xmlschema, em Python puro (celular). None quando não há nenhum."""
    try:
        from lxml import etree
    except ImportError:
        etree = None
    if etree is not None:
        esquema = etree.XMLSchema(etree.parse(caminho))

        def confere(xml: bytes) -> list[str]:
            if esquema.validate(etree.fromstring(xml)):
                return []
            return [f"linha {e.line}: {e.message}" for e in esquema.error_log]

        return confere
    try:
        import xmlschema
    except ImportError:
        return None
    esquema = xmlschema.XMLSchema(caminho)

    def confere(xml: bytes) -> list[str]:
        return [f"{e.path}: {e.reason}" for e in esquema.iter_errors(xml.decode("utf-8"))]

    return confere


def conferir_esquema(raiz, xsd: Path = XSD_DPS) -> list[str]:
    """Confere o XML contra o XSD oficial. Devolve a lista de falhas (vazia = certo).

    Confere o texto final, que é o que o governo vai ler. Sem validador
    instalado devolve vazio: as regras de `validar` continuam valendo e o
    governo confere o esquema ao receber.
    """
    confere = _esquema(str(xsd))
    return confere(xml_bytes(raiz)) if confere else []


def xml_bytes(raiz) -> bytes:
    """XML final em UTF-8, com a declaração e sem espaços entre os elementos."""
    return xmlu.documento(raiz)
