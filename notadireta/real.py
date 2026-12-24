"""Lucro real: percentuais usados na nota de serviço de quem apura pelo lucro efetivo.

Na nota, o lucro real só difere do presumido em duas coisas:

  PIS     1,65 %   regime não cumulativo, Lei 10.637/2002, art. 2º
  COFINS  7,60 %   regime não cumulativo, Lei 10.833/2003, art. 2º

e na estimativa de tributos: o IRPJ e a CSLL não têm percentual por nota, porque incidem sobre o
lucro apurado no período (receitas menos custos e despesas dedutíveis), e não sobre o faturamento.
Por isso ficam fora do percentual aproximado que vai na nota; a Lei 12.741/2012 (art. 1º, § 5º)
também não os inclui na conta.

Há atividades de serviço que continuam no regime cumulativo mesmo no lucro real (Lei 10.833/2003,
art. 10): nesse caso a empresa troca as alíquotas em Minha empresa para 0,65 % e 3,00 %.
É estimativa: quem apura o imposto é a contabilidade da empresa.
"""
from __future__ import annotations

from decimal import Decimal

PIS = Decimal("1.65")
COFINS = Decimal("7.60")


def federal(pis: Decimal | None, cofins: Decimal | None) -> Decimal:
    """Percentual aproximado dos tributos federais sobre o valor do serviço (PIS e COFINS)."""
    return (PIS if pis is None else pis) + (COFINS if cofins is None else cofins)
