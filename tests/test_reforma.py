"""Reforma tributária: o que muda na nota conforme a data do serviço (notadireta/reforma.py)."""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import pytest

from notadireta import dps as D, ponte as P, presumido, real, reforma
from tests.conftest import NS, nota_simples

DEZEMBRO = dt.date(2026, 12, 31)
JANEIRO = dt.date(2027, 1, 1)


def _t(raiz, caminho):
    alvo = raiz.find(".//" + "/".join(f"{{{NS}}}{p}" for p in caminho.split("/")))
    return None if alvo is None else alvo.text


def _grupo(raiz, nome):
    return raiz.find(f".//{{{NS}}}{nome}")


def _fora_do_simples(regime, competencia):
    n = nota_simples()
    n.emitente.regime = regime
    n.emitente.aliq_iss = Decimal("5.00")
    modulo = real if regime == D.REAL else presumido
    n.emitente.aliq_pis, n.emitente.aliq_cofins = modulo.PIS, modulo.COFINS
    n.trib.perc_tributos_sn = None
    n.competencia = competencia
    n.emissao = dt.datetime.combine(competencia, dt.time(10, 0)).astimezone()
    return n


# --- datas e números da lei ---------------------------------------------------------

def test_pis_e_cofins_acabam_na_virada_de_2027():
    assert reforma.tem_pis_cofins(DEZEMBRO) and not reforma.tem_pis_cofins(JANEIRO)
    assert not reforma.cobrado_por_fora(DEZEMBRO) and reforma.cobrado_por_fora(JANEIRO)


def test_aliquotas_de_2027_sao_as_da_resolucao_do_senado():
    a = reforma.aliquotas(JANEIRO)
    assert (a.cbs, a.ibs_uf, a.ibs_mun, a.ibs) == (Decimal("10.40"), Decimal("0.05"), Decimal("0.05"), Decimal("0.10"))
    assert reforma.aliquotas(DEZEMBRO) is None                 # 2026 é ano de teste: nada é somado ao preço
    assert reforma.aliquotas(dt.date(2028, 1, 1)) is None      # ainda não publicada: não se inventa número


def test_exemplo_da_cartilha_da_receita():
    # "Valor do serviço: R$ 100,00 · CBS: R$ 10,40 · IBS: R$ 0,10 · Total: R$ 110,50"
    e = reforma.estimativa(JANEIRO, Decimal("100"), Decimal("0"), Decimal("0"), "000001")
    assert (e.cbs, e.ibs, e.total) == (Decimal("10.40"), Decimal("0.10"), Decimal("10.50"))


def test_base_tira_o_desconto_e_o_iss():
    # vBC = vServ - descIncond - vISSQN (Anexo I, de 2027 a 2032)
    e = reforma.estimativa(JANEIRO, Decimal("1000"), Decimal("100"), Decimal("45"), "000001")
    assert e.base == Decimal("855") and e.cbs == Decimal("88.92") and e.ibs == Decimal("0.86")


def test_sem_estimativa_quando_a_regra_e_outra():
    assert reforma.estimativa(DEZEMBRO, Decimal("100"), Decimal("0"), Decimal("0"), "000001") is None
    assert reforma.estimativa(JANEIRO, Decimal("100"), Decimal("0"), Decimal("0"), "200052") is None   # alíquota reduzida
    assert reforma.estimativa(dt.date(2028, 3, 1), Decimal("100"), Decimal("0"), Decimal("0"), "000001") is None


def test_limite_do_mei_por_ano():
    assert reforma.limite_mei(2026) == Decimal("81000.00")
    assert reforma.limite_mei(2027) == Decimal("110000.00") == reforma.limite_mei(2030)


# --- a nota ---------------------------------------------------------------------------

@pytest.mark.parametrize("regime", [D.NORMAL, D.REAL])
def test_nota_de_dezembro_de_2026_ainda_leva_pis_e_cofins(emissor, regime):
    n = _fora_do_simples(regime, DEZEMBRO)
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _t(raiz, "piscofins/vPis") is not None and _t(raiz, "piscofins/vCofins") is not None


@pytest.mark.parametrize("regime, federais", [(D.NORMAL, "7.68"), (D.REAL, "0.00")])
def test_nota_de_janeiro_de_2027_sai_sem_pis_e_cofins(emissor, regime, federais):
    n = _fora_do_simples(regime, JANEIRO)
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _grupo(raiz, "piscofins") is None and _grupo(raiz, "tribFed") is None
    # Presumido: sobram IRPJ (4,80) e CSLL (2,88). Real: nada por nota.
    assert _t(raiz, "totTrib/pTotTrib/pTotTribFed") == federais
    assert _t(raiz, "totTrib/pTotTrib/pTotTribMun") == "5.00"
    assert _grupo(raiz, "IBSCBS") is not None       # a classificação do IBS/CBS continua indo


def test_retencao_da_csll_continua_em_2027_sem_o_grupo_do_pis(emissor):
    n = _fora_do_simples(D.NORMAL, JANEIRO)
    n.trib.ret_csll = Decimal("15.00")
    emissor.completar(n)
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _t(raiz, "tribFed/vRetCSLL") == "15.00" and _grupo(raiz, "piscofins") is None


def test_retencao_de_pis_e_cofins_em_2027_impede_a_nota(emissor):
    n = _fora_do_simples(D.NORMAL, JANEIRO)
    n.trib.pis_cofins_retidos = True
    emissor.completar(n)
    assert any("01/01/2027" in p.texto for p in D.impeditivos(D.validar(n)))
    n.competencia = DEZEMBRO
    n.trib.aliq_pis = n.trib.aliq_cofins = None
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []


# --- o resumo que a pessoa vê antes de emitir ------------------------------------------

def _chama(metodo, **argumentos):
    r = json.loads(P.chamar(metodo, json.dumps(argumentos)))
    assert r["ok"], r
    return r["dado"]


def _empresa(emissor, governo, regime):
    emissor._transporte = governo     # salvar a empresa recria a conexão: tem de continuar no governo simulado
    P.iniciar(emissor=emissor)
    dados = {"documento": "11.222.333/0001-81", "nome": "Empresa de Teste Ltda", "municipio": "4314902", "regime": regime}
    if regime in ("NORMAL", "REAL"):
        dados["aliq_iss"] = "5,00"
    _chama("salvar_empresa", dados=dados)


def _formulario(data, **extra):
    return {
        "sem_cliente": True, "servico": {"codigo": "170101", "descricao": "Consultoria em gestão"},
        "valor": "1.000,00", "data": data, **extra,
    }


def _nomes(r):
    return [d["nome"] for d in r["detalhe"]]


def test_resumo_do_presumido_muda_na_virada(emissor, governo):
    _empresa(emissor, governo, "NORMAL")
    assert _chama("estado")["fim_pis_cofins"] == "2027-01-01"

    antes = _chama("conferir", nota=_formulario("2026-12-31"))
    assert _nomes(antes) == ["ISS", "PIS", "COFINS", "IRPJ", "CSLL"]
    assert antes["total_cliente"] == ""
    assert "R$ 163,30" in antes["tributos"][0]

    depois = _chama("conferir", nota=_formulario("2027-01-01"))
    assert _nomes(depois) == ["ISS", "IRPJ", "CSLL", "CBS", "IBS"]
    valores = {d["nome"]: (d["perc"], d["valor"]) for d in depois["detalhe"]}
    # Base da CBS e do IBS: 1.000,00 - ISS de 50,00 = 950,00.
    assert valores["CBS"] == ("10,40 %", "R$ 98,80") and valores["IBS"] == ("0,10 %", "R$ 0,96")
    assert "R$ 126,80" in depois["tributos"][0] and "dentro do preço" in depois["tributos"][0]
    assert depois["total_cliente"] == "R$ 1.099,76"
    assert any("deixaram de existir" in t for t in depois["tributos"])
    # (a data ainda é futura no dia em que este teste foi escrito; o que importa é não haver queixa de PIS/COFINS)
    assert not any("PIS" in p["texto"] for p in depois["problemas"])


def test_resumo_soma_cbs_e_ibs_ao_liquido_com_retencao(emissor, governo):
    _empresa(emissor, governo, "NORMAL")
    r = _chama("conferir", nota=_formulario("2027-02-10", iss_retido=True, ret_irrf="15,00", pis_cofins_retidos=True))
    # vTotNF = vLiq + vCBS + vIBSTot: (1.000 - 15 de IRRF - 50 de ISS retido) + 98,80 + 0,96.
    assert r["liquido"] == "R$ 935,00" and r["total_cliente"] == "R$ 1.034,76"
    assert not any("PIS" in p["texto"] for p in r["problemas"])     # a marca antiga de PIS e COFINS retidos é ignorada
    assert not any("PIS e COFINS retidos" in t for t in r["tributos"])


def test_resumo_do_lucro_real_em_2027(emissor, governo):
    _empresa(emissor, governo, "REAL")
    r = _chama("conferir", nota=_formulario("2027-01-15"))
    assert _nomes(r) == ["ISS", "CBS", "IBS"] and r["total_cliente"] == "R$ 1.099,76"


def test_resumo_do_simples_e_do_mei_em_2027(emissor, governo):
    _empresa(emissor, governo, "SIMPLES")
    r = _chama("conferir", nota=_formulario("2027-01-15"))
    assert r["total_cliente"] == "" and r["detalhe"] == []
    assert any("modelo híbrido" in t for t in r["tributos"])
    assert not any("híbrido" in t for t in _chama("conferir", nota=_formulario("2026-12-15"))["tributos"])

    _empresa(emissor, governo, "MEI")
    assert any("R$ 110.000,00" in t for t in _chama("conferir", nota=_formulario("2027-01-15"))["tributos"])
    assert any("R$ 81.000,00" in t for t in _chama("conferir", nota=_formulario("2026-12-15"))["tributos"])
