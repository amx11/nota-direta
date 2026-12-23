"""Simples Nacional: alíquota efetiva e parcela do ISS para serviços.

Fonte: Lei Complementar nº 123/2006, Anexos III, IV e V na redação da LC nº
155/2016 (vigência 01/01/2018), art. 18 §§ 1º-A, 5º-J e 5º-M e art. 21 § 4º.
Tabelas conferidas no texto do Planalto em 23/12/2026.

  alíquota efetiva = (RBT12 x alíquota nominal - parcela a deduzir) / RBT12

RBT12 é a receita bruta dos 12 meses anteriores ao mês da nota.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

LIMITE = Decimal("4800000.00")     # acima disso a empresa sai do Simples
SUBLIMITE = Decimal("3600000.00")  # acima disso o ISS é recolhido fora do Simples
FATOR_R_MINIMO = Decimal("0.28")   # folha/receita a partir da qual vale o Anexo III
TETO_ISS = Decimal("5")            # % efetivo máximo de ISS

# (limite superior da faixa, alíquota nominal %, parcela a deduzir R$, % do ISS na repartição)
ANEXOS: dict[str, list[tuple[Decimal, Decimal, Decimal, Decimal | None]]] = {
    "III": [
        (Decimal("180000"), Decimal("6.00"), Decimal("0"), Decimal("33.50")),
        (Decimal("360000"), Decimal("11.20"), Decimal("9360"), Decimal("32.00")),
        (Decimal("720000"), Decimal("13.50"), Decimal("17640"), Decimal("32.50")),
        (Decimal("1800000"), Decimal("16.00"), Decimal("35640"), Decimal("32.50")),
        (Decimal("3600000"), Decimal("21.00"), Decimal("125640"), Decimal("33.50")),
        (Decimal("4800000"), Decimal("33.00"), Decimal("648000"), None),
    ],
    "IV": [
        (Decimal("180000"), Decimal("4.50"), Decimal("0"), Decimal("44.50")),
        (Decimal("360000"), Decimal("9.00"), Decimal("8100"), Decimal("40.00")),
        (Decimal("720000"), Decimal("10.20"), Decimal("12420"), Decimal("40.00")),
        (Decimal("1800000"), Decimal("14.00"), Decimal("39780"), Decimal("40.00")),
        (Decimal("3600000"), Decimal("22.00"), Decimal("183780"), Decimal("40.00")),
        (Decimal("4800000"), Decimal("33.00"), Decimal("828000"), None),
    ],
    "V": [
        (Decimal("180000"), Decimal("15.50"), Decimal("0"), Decimal("14.00")),
        (Decimal("360000"), Decimal("18.00"), Decimal("4500"), Decimal("17.00")),
        (Decimal("720000"), Decimal("19.50"), Decimal("9900"), Decimal("19.00")),
        (Decimal("1800000"), Decimal("20.50"), Decimal("17100"), Decimal("21.00")),
        (Decimal("3600000"), Decimal("23.00"), Decimal("62100"), Decimal("23.50")),
        (Decimal("4800000"), Decimal("30.50"), Decimal("540000"), None),
    ],
}

# Código da atividade do Simples (Anexo VIII da NFS-e, coluna COD_ATIV_SN) -> anexo.
# "R" = depende do fator R (Anexo III se folha/receita >= 28%, senão Anexo V).
ANEXO_DA_ATIVIDADE = {
    "7": "III", "8": "III", "9": "R", "10": "III", "11": "III", "12": "III", "13": "IV", "14": "IV",
}
SEM_ISS_NO_SIMPLES = {"8", "11"}  # ISS fixo em guia do município / locação sem ISS


class SimplesErro(Exception):
    pass


@dataclass
class Calculo:
    anexo: str
    faixa: int                 # 1 a 6
    nominal: Decimal           # %
    deduzir: Decimal           # R$
    efetiva: Decimal           # % com 2 casas
    iss_efetivo: Decimal | None  # % com 2 casas; None quando o ISS não vai no Simples
    fator_r: Decimal | None = None

    def tributos(self, valor: Decimal) -> Decimal:
        """Valor aproximado dos tributos do Simples sobre o valor da nota."""
        return (valor * self.efetiva / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _duas_casas(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fator_r(folha12: Decimal, rbt12: Decimal) -> Decimal | None:
    """Folha de salários (com encargos) dos 12 meses dividida pela receita dos 12 meses."""
    if rbt12 <= 0:
        return None
    return folha12 / rbt12


def anexo_da_atividade(cod_atividade: str, folha12: Decimal | None = None, rbt12: Decimal | None = None) -> str:
    """'III', 'IV' ou 'V' para o código de atividade do Simples.

    Lança SimplesErro para atividade impedida ('IMP') ou desconhecida.
    """
    cod = (cod_atividade or "").lstrip("0") or "0"
    if (cod_atividade or "").upper() == "IMP":
        raise SimplesErro("Esta atividade não pode ser exercida por empresa do Simples Nacional.")
    regra = ANEXO_DA_ATIVIDADE.get(cod)
    if regra is None:
        raise SimplesErro(f"Atividade do Simples desconhecida: {cod_atividade}.")
    if regra != "R":
        return regra
    r = fator_r(folha12 or Decimal("0"), rbt12 or Decimal("0"))
    return "III" if r is not None and r >= FATOR_R_MINIMO else "V"


def calcular(anexo: str, rbt12: Decimal, cod_atividade: str = "", folha12: Decimal | None = None) -> Calculo:
    """Alíquota efetiva e ISS efetivo do anexo para a receita dos 12 meses anteriores.

    Sem receita anterior (empresa no primeiro mês), vale a alíquota nominal da 1ª faixa.
    """
    if anexo not in ANEXOS:
        raise SimplesErro(f"Anexo desconhecido: {anexo}.")
    if rbt12 < 0:
        raise SimplesErro("A receita dos 12 meses não pode ser negativa.")
    if rbt12 > LIMITE:
        raise SimplesErro("Receita acima de R$ 4.800.000,00 em 12 meses: fora do limite do Simples Nacional.")
    faixas = ANEXOS[anexo]
    indice = next(i for i, f in enumerate(faixas) if rbt12 <= f[0])
    _, nominal, deduzir, parte_iss = faixas[indice]
    if rbt12 == 0:
        efetiva = nominal
    else:
        efetiva = (rbt12 * nominal / 100 - deduzir) / rbt12 * 100
    cod = (cod_atividade or "").lstrip("0")
    if parte_iss is None or cod in SEM_ISS_NO_SIMPLES:
        iss = None
    else:
        iss = min(efetiva * parte_iss / 100, TETO_ISS)
    r = fator_r(folha12, rbt12) if folha12 is not None else None
    return Calculo(
        anexo=anexo, faixa=indice + 1, nominal=nominal, deduzir=deduzir,
        efetiva=_duas_casas(efetiva), iss_efetivo=None if iss is None else _duas_casas(iss), fator_r=r,
    )


def calcular_para_atividade(cod_atividade: str, rbt12: Decimal, folha12: Decimal | None = None) -> Calculo:
    return calcular(anexo_da_atividade(cod_atividade, folha12, rbt12), rbt12, cod_atividade, folha12)
