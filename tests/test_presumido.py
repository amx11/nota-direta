"""Empresa fora do Simples (lucro presumido): regras do Anexo I para opSimpNac = 1."""
from __future__ import annotations

import json
from decimal import Decimal

from notadireta import dps as D, ponte as P, presumido
from tests.conftest import NS, nota_simples


def nota_presumido():
    n = nota_simples()
    n.emitente.regime = D.NORMAL
    n.emitente.aliq_iss = Decimal("5.00")
    n.emitente.aliq_pis, n.emitente.aliq_cofins = presumido.PIS, presumido.COFINS
    n.trib.perc_tributos_sn = None
    return n


def _t(raiz, caminho):
    alvo = raiz.find(".//" + "/".join(f"{{{NS}}}{p}" for p in caminho.split("/")))
    return None if alvo is None else alvo.text


def test_percentuais_da_lei():
    # 15 % e 9 % sobre a base presumida de 32 % da receita de serviços.
    assert presumido.IRPJ == Decimal("32") * Decimal("15") / 100
    assert presumido.CSLL == Decimal("32") * Decimal("9") / 100
    assert presumido.federal(None, None) == Decimal("11.33")


def test_dps_do_lucro_presumido_passa_no_esquema_oficial(emissor):
    n = nota_presumido()
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _t(raiz, "regTrib/opSimpNac") == "1"
    assert _t(raiz, "regTrib/regApTribSN") is None            # E0162
    assert _t(raiz, "totTrib/indTotTrib") is None and _t(raiz, "totTrib/pTotTribSN") is None   # E0713
    assert _t(raiz, "totTrib/pTotTrib/pTotTribFed") == "11.33"
    assert _t(raiz, "totTrib/pTotTrib/pTotTribMun") == "5.00"
    assert _t(raiz, "tribMun/pAliq") is None                   # E0617: cidade ativa não leva alíquota
    # PIS e COFINS de apuração própria: valor = base x alíquota (E0694, E0696)
    assert _t(raiz, "piscofins/CST") == "01" and _t(raiz, "piscofins/vBCPisCofins") == "1500.00"
    assert _t(raiz, "piscofins/vPis") == "9.75" and _t(raiz, "piscofins/vCofins") == "45.00"
    assert _t(raiz, "piscofins/tpRetPisCofins") == "0"


def test_retencoes_e_aliquota_para_cidade_nao_ativa(emissor):
    n = nota_presumido()
    n.trib.aliquota_iss = Decimal("5.00")      # E0619
    n.trib.ret_irrf, n.trib.ret_csll = Decimal("22.50"), Decimal("15.00")
    n.trib.pis_cofins_retidos = True
    n.trib.desconto_incondicionado = Decimal("100.00")
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _t(raiz, "tribMun/pAliq") == "5.00"
    assert _t(raiz, "piscofins/vBCPisCofins") == "1400.00" and _t(raiz, "piscofins/vPis") == "9.10"
    assert _t(raiz, "piscofins/tpRetPisCofins") == "3"
    assert _t(raiz, "tribFed/vRetIRRF") == "22.50" and _t(raiz, "tribFed/vRetCSLL") == "15.00"
    n.trib.ret_csll = None
    assert D.tipo_retencao_pis_cofins(n.trib) == "4"
    n.trib.pis_cofins_retidos = False
    n.trib.ret_csll = Decimal("1")
    assert D.tipo_retencao_pis_cofins(n.trib) == "8"


def test_regras_que_impedem(emissor):
    n = nota_presumido()
    emissor.completar(n)
    n.trib.perc_tributos_sn = Decimal("6")
    assert "E0713" in {p.regra for p in D.validar(n)}
    n = nota_presumido()
    n.emitente.aliq_iss = None                  # sem alíquota não há percentual municipal
    emissor.completar(n)
    assert any("municipais" in p.texto for p in D.impeditivos(D.validar(n)))
    n = nota_presumido()
    n.trib.aliquota_iss = Decimal("7")
    emissor.completar(n)
    assert "E0595" in {p.regra for p in D.validar(n)}


def _chama(metodo, **argumentos):
    r = json.loads(P.chamar(metodo, json.dumps(argumentos)))
    return r


def test_pela_tela_do_cadastro_a_nota(emissor, governo):
    emissor.banco.salvar_servico({"apelido": "Consultoria", "codigo": "170101", "descricao": "Consultoria", "valor": "1000.00"})
    emissor._transporte = governo     # salvar a empresa recria a conexão: tem de continuar no governo simulado
    P.iniciar(emissor=emissor)
    base = {"documento": "11.222.333/0001-81", "nome": "Empresa de Teste Ltda", "municipio": "4314902", "regime": "NORMAL"}
    r = _chama("salvar_empresa", dados=base)
    assert not r["ok"] and "ISS" in r["erro"]
    r = _chama("salvar_empresa", dados={**base, "aliq_iss": "5,00"})
    assert r["ok"], r
    assert r["dado"]["empresa"]["regime"] == "NORMAL" and r["dado"]["empresa"]["aliq_pis"] == "0,65"
    cliente = {"documento": "11.444.777/0001-61", "nome": "Cliente S.A.",
               "endereco": {"cep": "90010000", "logradouro": "Rua A", "numero": "1", "bairro": "Centro", "municipio": "4314902"}}
    form = {"sem_cliente": False, "cliente": cliente, "servico": {"codigo": "170101", "descricao": "Consultoria em gestão"},
            "valor": "1.000,00", "ret_irrf": "15,00", "pis_cofins_retidos": True,
            "data": "2026-12-15"}   # PIS e COFINS só existem até 2026: a data fica fixa (ver tests/test_reforma.py)
    r = _chama("conferir", nota=form)["dado"]
    assert r["pode_emitir"], r
    assert "R$ 163,30" in r["tributos"][0] and "16,33 %" in r["tributos"][0]      # 5 + 0,65 + 3 + 4,8 + 2,88
    assert [d["nome"] for d in r["detalhe"]] == ["ISS", "PIS", "COFINS", "IRPJ", "CSLL"]
    assert r["liquido"] == "R$ 948,50"                                           # 1000 - 15 - 36,50
    r = _chama("emitir", nota=form)
    assert r["ok"] and r["dado"]["ok"], json.dumps(r, ensure_ascii=True)[:1500]


# --- lucro real: mesma nota do presumido, com PIS e COFINS não cumulativos e sem IRPJ/CSLL por nota -------

def nota_real():
    from notadireta import real

    n = nota_simples()
    n.emitente.regime = D.REAL
    n.emitente.aliq_iss = Decimal("5.00")
    n.emitente.aliq_pis, n.emitente.aliq_cofins = real.PIS, real.COFINS
    n.trib.perc_tributos_sn = None
    return n


def test_percentuais_do_lucro_real():
    from notadireta import real

    assert (real.PIS, real.COFINS) == (Decimal("1.65"), Decimal("7.60"))
    assert real.federal(None, None) == Decimal("9.25")                       # só PIS e COFINS
    assert real.federal(Decimal("0.65"), Decimal("3.00")) == Decimal("3.65")  # atividade que ficou no cumulativo
    assert D.REGIMES[D.REAL] == D.REGIMES[D.NORMAL] == "1" and D.FORA_DO_SIMPLES == (D.NORMAL, D.REAL)


def test_dps_do_lucro_real_passa_no_esquema_oficial(emissor):
    n = nota_real()
    emissor.completar(n)
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert _t(raiz, "regTrib/opSimpNac") == "1" and _t(raiz, "regTrib/regApTribSN") is None
    assert _t(raiz, "totTrib/indTotTrib") is None and _t(raiz, "totTrib/pTotTribSN") is None
    assert _t(raiz, "totTrib/pTotTrib/pTotTribFed") == "9.25"      # sem IRPJ e CSLL, que são sobre o lucro do período
    assert _t(raiz, "totTrib/pTotTrib/pTotTribMun") == "5.00"
    # PIS e COFINS não cumulativos: valor = base x alíquota (E0694, E0696)
    assert _t(raiz, "piscofins/CST") == "01" and _t(raiz, "piscofins/vBCPisCofins") == "1500.00"
    assert _t(raiz, "piscofins/pAliqPis") == "1.65" and _t(raiz, "piscofins/pAliqCofins") == "7.60"
    assert _t(raiz, "piscofins/vPis") == "24.75" and _t(raiz, "piscofins/vCofins") == "114.00"


def test_lucro_real_pela_tela_do_cadastro_a_nota(emissor, governo):
    emissor.banco.salvar_servico({"apelido": "Consultoria", "codigo": "170101", "descricao": "Consultoria", "valor": "1000.00"})
    emissor._transporte = governo
    P.iniciar(emissor=emissor)
    base = {"documento": "11.222.333/0001-81", "nome": "Empresa de Teste Ltda", "municipio": "4314902", "regime": "REAL"}
    r = _chama("salvar_empresa", dados=base)
    assert not r["ok"] and "ISS" in r["erro"]
    r = _chama("salvar_empresa", dados={**base, "aliq_iss": "5,00"})
    assert r["ok"], r
    e = r["dado"]["empresa"]
    assert e["regime"] == "REAL" and e["aliq_pis"] == "1,65" and e["aliq_cofins"] == "7,60"    # padrão não cumulativo
    cliente = {"documento": "11.444.777/0001-61", "nome": "Cliente S.A.",
               "endereco": {"cep": "90010000", "logradouro": "Rua A", "numero": "1", "bairro": "Centro", "municipio": "4314902"}}
    form = {"sem_cliente": False, "cliente": cliente, "servico": {"codigo": "170101", "descricao": "Consultoria em gestão"},
            "valor": "1.000,00", "ret_irrf": "15,00", "pis_cofins_retidos": True,
            "data": "2026-12-15"}   # PIS e COFINS só existem até 2026: a data fica fixa (ver tests/test_reforma.py)
    r = _chama("conferir", nota=form)["dado"]
    assert r["pode_emitir"], r
    assert "Lucro real" in r["tributos"][0] and "R$ 142,50" in r["tributos"][0] and "14,25 %" in r["tributos"][0]   # 5 + 1,65 + 7,60
    assert "IRPJ" in r["tributos"][1] and "lucro do período" in r["tributos"][1]
    assert [d["nome"] for d in r["detalhe"]] == ["ISS", "PIS", "COFINS"]
    assert r["liquido"] == "R$ 892,50"                                          # 1000 - 15 - 92,50 (PIS e COFINS retidos)
    r = _chama("emitir", nota=form)
    assert r["ok"] and r["dado"]["ok"], json.dumps(r, ensure_ascii=True)[:1500]
    # a atividade que continua no cumulativo troca as alíquotas e elas ficam
    r = _chama("salvar_empresa", dados={**base, "aliq_iss": "5,00", "aliq_pis": "0,65", "aliq_cofins": "3,00"})
    assert r["ok"] and r["dado"]["empresa"]["aliq_pis"] == "0,65" and r["dado"]["empresa"]["regime"] == "REAL"
    # regime desconhecido é recusado
    r = _chama("salvar_empresa", dados={**base, "regime": "LUCRO", "aliq_iss": "5,00"})
    assert not r["ok"] and "Lucro Real" in r["erro"]
