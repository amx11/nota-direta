"""Reforma tributária do consumo: o que muda na nota de serviço conforme a data.

Tudo aqui depende da competência (a data do serviço), não do dia da emissão:
uma nota de dezembro de 2026 emitida em janeiro de 2027 segue as regras de 2026.

  PIS e COFINS   Extintos em 01/01/2027 (Emenda Constitucional 132/2023, ADCT,
                 art. 126; LC 214/2025). A NT 009 da NFS-e (v1.02) confirma na
                 fórmula da base do IBS/CBS: "– vPIS – vCOFINS (até 2026)".
  CBS em 2027    10,4 %: alíquota de referência de 10,5 % (Resolução do Senado
                 nº 61/2026) menos 0,1 ponto em 2027 e 2028 (LC 214, art. 347).
  IBS em 2027    0,1 %: 0,05 % do estado e 0,05 % do município (LC 214, art. 344).
  Por fora       A partir de 2027 a CBS e o IBS são somados ao preço: no Anexo I,
                 vTotNF = vLiq (em 2026) e vTotNF = vLiq + vCBS + vIBSTot (de 2027
                 em diante). A base é vBC = vServ – descIncond – vISSQN (2027 a 2032).
  Limite do MEI  R$ 81 mil até 2026 (LC 123/2006, art. 18-A, § 1º) e R$ 110 mil a
                 partir de 2027 (LC 238/2026, art. 2º).

Fonte das alíquotas e do limite: cartilha da Receita Federal "CBS: o que muda no
seu dia a dia em 2027", de 18/12/2026. O Senado revê a alíquota de referência todo
ano: sem alíquota publicada para o ano, `aliquotas` devolve None e o programa não
estima nada. Quem calcula o IBS e a CBS da nota é sempre o governo; os números
daqui servem só para o prestador saber, antes de emitir, quanto vai cobrar.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

FIM_PIS_COFINS = dt.date(2027, 1, 1)
INICIO_POR_FORA = dt.date(2026, 1, 1)

# Classificação "tributada integralmente pelo IBS e pela CBS": a única em que a
# alíquota-padrão vale sem redução. As demais têm regra própria (redução, alíquota
# zero, regime específico) e ficam sem estimativa.
CLASSIFICACAO_INTEGRAL = "000001"

_CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class Aliquotas:
    cbs: Decimal
    ibs_uf: Decimal
    ibs_mun: Decimal

    @property
    def ibs(self) -> Decimal:
        return self.ibs_uf + self.ibs_mun


# Alíquotas-padrão por ano de competência. Só entra aqui o que já foi publicado.
_ALIQUOTAS = {
    2027: Aliquotas(cbs=Decimal("10.40"), ibs_uf=Decimal("0.05"), ibs_mun=Decimal("0.05")),
}

# Limite anual de faturamento do MEI: (primeiro ano em que vale, valor).
_LIMITE_MEI = (
    (2027, Decimal("110000.00")),
    (0, Decimal("81000.00")),
)


def tem_pis_cofins(competencia: dt.date | None) -> bool:
    """O PIS e a COFINS existem para notas com competência até 31/12/2026."""
    return competencia is None or competencia < FIM_PIS_COFINS


def cobrado_por_fora(competencia: dt.date | None) -> bool:
    """A CBS e o IBS são somados ao preço do serviço (de 2027 em diante)."""
    return competencia is not None and competencia >= INICIO_POR_FORA


def aliquotas(competencia: dt.date | None) -> Aliquotas | None:
    """Alíquotas-padrão da CBS e do IBS cobrados por fora; None quando não se
    aplicam (até 2026) ou ainda não foram publicadas para o ano."""
    if not cobrado_por_fora(competencia):
        return None
    return _ALIQUOTAS.get(competencia.year)


@dataclass(frozen=True)
class Estimativa:
    base: Decimal
    cbs: Decimal
    ibs: Decimal
    aliquotas: Aliquotas

    @property
    def total(self) -> Decimal:
        return self.cbs + self.ibs


def estimativa(
    competencia: dt.date | None, valor: Decimal, desconto: Decimal, iss: Decimal, classificacao: str,
) -> Estimativa | None:
    """CBS e IBS aproximados de uma nota do regime regular.

    `iss` é o valor do ISS da nota (zero quando o serviço não paga ISS). Devolve
    None quando não há o que estimar: antes de 2027, ano sem alíquota publicada ou
    classificação com regra própria.
    """
    a = aliquotas(competencia)
    if a is None or classificacao != CLASSIFICACAO_INTEGRAL:
        return None
    base = max(valor - desconto - iss, Decimal("0"))
    # Cada parcela é arredondada em separado, como na nota (IBS do estado e do município).
    ibs = (base * a.ibs_uf / 100).quantize(_CENTAVO) + (base * a.ibs_mun / 100).quantize(_CENTAVO)
    return Estimativa(base=base, cbs=(base * a.cbs / 100).quantize(_CENTAVO), ibs=ibs, aliquotas=a)


def limite_mei(ano: int) -> Decimal:
    """Limite anual de faturamento do MEI no ano informado."""
    return next(valor for desde, valor in _LIMITE_MEI if ano >= desde)
