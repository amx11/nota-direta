"""Lucro presumido: percentuais usados na estimativa de tributos da nota de serviço.

A nota de quem está fora do Simples leva o percentual aproximado de tributos
(Lei 12.741/2012) e, se a empresa quiser, o PIS e a COFINS de apuração própria.
Os números abaixo são os do regime cumulativo, para prestação de serviços:

  PIS     0,65 %   Lei 9.715/1998, art. 8º, I
  COFINS  3,00 %   Lei 9.718/1998, art. 8º
  IRPJ    4,80 %   15 % (Lei 9.249/1995, art. 3º) sobre a base presumida de 32 %
                   (Lei 9.249/1995, art. 15, § 1º, III, "a")
  CSLL    2,88 %   9 % (Lei 7.689/1988, art. 3º, III) sobre a base de 32 %
                   (Lei 9.249/1995, art. 20)

Fica de fora o adicional de 10 % do IRPJ (Lei 9.249/1995, art. 3º, § 1º), que
depende do lucro do trimestre e não de cada nota. É estimativa: quem apura o
imposto é a contabilidade da empresa.
"""
from __future__ import annotations

from decimal import Decimal

PIS = Decimal("0.65")
COFINS = Decimal("3.00")
IRPJ = Decimal("4.80")
CSLL = Decimal("2.88")


def federal(pis: Decimal | None, cofins: Decimal | None) -> Decimal:
    """Percentual aproximado dos tributos federais sobre o valor do serviço."""
    return (PIS if pis is None else pis) + (COFINS if cofins is None else cofins) + IRPJ + CSLL
