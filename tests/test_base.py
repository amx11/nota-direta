"""Documentos, tabelas, certificado, assinatura, Simples Nacional e montagem da DPS."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from lxml import etree

from notadireta import assinatura as A, certificado as C, documentos as doc, dps as D, eventos as EV, nfse as N, simples as SN, tabelas as T, xmlu as X
from tests.conftest import CNPJ_TESTE, CPF_TESTE, SENHA_TESTE, amostra_real, cria_pfx, dados_da_amostra, nota_mei, nota_simples

AMOSTRA = amostra_real()
REAL = dados_da_amostra()
NS = "{http://www.sped.fazenda.gov.br/nfse}"


# --- documentos -------------------------------------------------------------------

def test_cpf_e_cnpj():
    assert doc.valida_cpf("529.982.247-25")
    assert not doc.valida_cpf("529.982.247-26")
    assert not doc.valida_cpf("111.111.111-11")
    assert doc.valida_cnpj("11.222.333/0001-81")
    assert not doc.valida_cnpj("11.222.333/0001-82")
    assert not doc.valida_cnpj("00.000.000/0000-00")
    assert doc.formata_cnpj("11222333000181") == "11.222.333/0001-81"
    assert doc.tipo_documento("52998224725") == "CPF"
    assert doc.tipo_documento("11222333000181") == "CNPJ"
    assert doc.tipo_documento("123") == ""


def test_cnpj_alfanumerico_exemplo_da_receita():
    # Exemplo publicado pela Receita Federal para o CNPJ alfanumérico: 12.ABC.345/01DE-35
    assert doc.valida_cnpj("12.ABC.345/01DE-35")
    assert not doc.valida_cnpj("12.ABC.345/01DE-36")
    assert doc.limpa_documento("12.abc.345/01de-35") == "12ABC34501DE35"


def test_dinheiro():
    assert doc.decimal_br("1.234,56") == Decimal("1234.56")
    assert doc.decimal_br("R$ 50") == Decimal("50.00")
    assert doc.decimal_br("1234.5") == Decimal("1234.50")
    assert doc.decimal_br("abc") is None
    assert doc.valor_xml(Decimal("51.6")) == "51.60"
    assert doc.formata_moeda(Decimal("1234567.8")) == "R$ 1.234.567,80"


# --- tabelas ------------------------------------------------------------------------

def test_tabelas_oficiais():
    assert len(T.municipios()) == 5570
    assert T.municipio("4314902") == ("4314902", "Porto Alegre", "RS")
    assert T.buscar_municipios("porto alegre rs")[0][0] == "4314902"
    assert T.buscar_municipios("sao paulo")[0][0] == "3550308"
    assert all(len(m[2]) == 2 for m in T.municipios())
    assert T.servico("010101")[1].startswith("Análise e desenvolvimento")
    assert T.buscar_servicos("cabelei")[0][0] == "060101"
    assert T.buscar_servicos("01.01")[0][0] == "010101"
    assert T.formata_servico("010101") == "01.01.01"
    assert T.incidencia_iss("010101") == "EP"
    assert T.incidencia_iss("070201") == "LP" and T.grupo_exigido("070201") == "obra"
    assert ("9", ) == tuple(a[0] for a in T.atividades_sn("010101"))
    assert T.indops_do_servico("010101") == ["100301"]
    assert all(n[0] in T.nbs() for n in T.nbs_do_servico("010101"))


# --- certificado ----------------------------------------------------------------------

def test_certificado_pj(cert):
    assert cert.documento == CNPJ_TESTE and cert.tipo == "PJ"
    assert cert.titular == "EMPRESA DE TESTE LTDA"
    assert cert.cpf_responsavel == CPF_TESTE
    assert not cert.vencido() and cert.dias_para_vencer() > 300
    assert C.conferir_para_emitente(cert, CNPJ_TESTE) == []
    assert C.conferir_para_emitente(cert, "11444777000161")  # outra empresa: avisa


def test_certificado_pf_e_senha_errada():
    pfx = cria_pfx(cnpj=None, cpf=CPF_TESTE, nome="FULANO DE TAL")
    c = C.carregar_pfx(pfx, SENHA_TESTE)
    assert c.documento == CPF_TESTE and c.tipo == "PF"
    assert "MEI" in C.conferir_para_emitente(c, CNPJ_TESTE, mei=True)[0]
    with pytest.raises(C.CertificadoErro, match="senha"):
        C.carregar_pfx(pfx, "errada")
    with pytest.raises(C.CertificadoErro):
        C.carregar_pfx(b"isto nao e um pfx", "x")


def test_certificado_vencido_avisa():
    c = C.carregar_pfx(cria_pfx(dias=-10), SENHA_TESTE)
    assert c.vencido()
    assert any("venceu" in a for a in C.conferir_para_emitente(c, CNPJ_TESTE))


def test_guarda_protegida(pfx_bytes):
    assert not C.ha_guardado()
    C.guardar(pfx_bytes, SENHA_TESTE)
    assert C.ha_guardado()
    bruto = (C.marca.pasta_dados() / "certificado.bin").read_bytes()
    assert bruto != pfx_bytes and SENHA_TESTE.encode() not in (C.marca.pasta_dados() / "senha.bin").read_bytes()
    assert C.abrir_guardado().documento == CNPJ_TESTE
    C.remover_guardado()
    assert not C.ha_guardado()


def test_contexto_tls_nao_deixa_chave_em_disco(cert, tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ctx = C.contexto_tls(cert)
    assert ctx is not None
    assert list(tmp_path.glob("nd_*.pem")) == []


# --- assinatura: referência independente = nota real aceita pelo governo ----------------

def test_confere_assinaturas_de_nota_real():
    raiz = etree.parse(str(AMOSTRA)).getroot()
    # NFS-e assinada pela Sefin: canonicalização exclusiva com comentários + RSA-SHA256
    assert "nfse.gov.br" in A.verificar(raiz).subject.rfc4514_string()
    # DPS assinada pelo contribuinte: canonicalização 1.0 + RSA-SHA1
    dps = raiz.find(f"{NS}infNFSe/{NS}DPS")
    c = A.verificar(dps)
    assert C._documento_do_certificado(c) == (REAL["emit_cnpj"], "PJ")


def test_alteracao_em_nota_real_e_detectada():
    raiz = etree.parse(str(AMOSTRA)).getroot()
    dps = raiz.find(f"{NS}infNFSe/{NS}DPS")
    dps.find(f"{NS}infDPS/{NS}valores/{NS}vServPrest/{NS}vServ").text = "51.61"
    with pytest.raises(A.AssinaturaErro):
        A.verificar(dps)
    with pytest.raises(A.AssinaturaErro):
        A.verificar(raiz)


@pytest.mark.parametrize("perfil", ["sha256", "sha1"])
def test_assina_e_confere(cert, perfil):
    raiz = D.montar(nota_simples())
    ident = raiz[0].get("Id")
    A.assinar(raiz, ident, cert, perfil)
    assert raiz[-1].tag == f"{{{A.DSIG}}}Signature"
    # relido do texto, como o governo recebe
    relido = etree.fromstring(D.xml_bytes(raiz))
    assert A.verificar(relido).serial_number == cert.cert.serial_number
    assert D.conferir_esquema(raiz) == []
    assert b"ds:" not in D.xml_bytes(raiz)  # prefixo de namespace é rejeitado (E1228)
    relido.find(f"{NS}infDPS/{NS}nDPS").text = "8"
    with pytest.raises(A.AssinaturaErro):
        A.verificar(relido)


def test_assinar_de_novo_nao_duplica(cert):
    raiz = D.montar(nota_mei())
    A.assinar(raiz, raiz[0].get("Id"), cert)
    A.assinar(raiz, raiz[0].get("Id"), cert)
    assert len(raiz.findall(f"{{{A.DSIG}}}Signature")) == 1


# --- XML em Python puro: referência independente = lxml e a nota real -------------------------

def _c14n_lxml(el, exclusiva):
    import copy

    return etree.tostring(copy.deepcopy(el), method="c14n", exclusive=exclusiva, with_comments=False)


def test_forma_canonica_pura_igual_a_da_lxml_na_nota_real():
    bruto = AMOSTRA.read_bytes()
    raiz = etree.fromstring(bruto)
    alvos = [raiz, raiz.find(f"{NS}infNFSe"), raiz.find(f"{NS}infNFSe/{NS}DPS"), raiz.find(f"{NS}infNFSe/{NS}DPS/{NS}infDPS"),
             raiz.find(f"{{{A.DSIG}}}Signature/{{{A.DSIG}}}SignedInfo")]
    puro = X.analisa(bruto)  # lido pela biblioteca padrão, sem lxml
    alvos_puros = [puro, puro.find(f"{NS}infNFSe"), puro.find(f"{NS}infNFSe/{NS}DPS"), puro.find(f"{NS}infNFSe/{NS}DPS/{NS}infDPS"),
                   puro.find(f"{{{A.DSIG}}}Signature/{{{A.DSIG}}}SignedInfo")]
    for a, b in zip(alvos, alvos_puros):
        esperado = _c14n_lxml(a, exclusiva=True)
        assert _c14n_lxml(a, exclusiva=False) == esperado  # nestes documentos as duas canonicalizações coincidem
        assert X.canonico(a) == esperado    # elemento da lxml, escrita pura
        assert X.canonico(b) == esperado    # leitura e escrita puras


def test_nota_real_confere_sem_lxml():
    puro = X.analisa(AMOSTRA.read_bytes())
    assert "nfse.gov.br" in A.verificar(puro).subject.rfc4514_string()
    dps = puro.find(f"{NS}infNFSe/{NS}DPS")
    assert C._documento_do_certificado(A.verificar(dps)) == (REAL["emit_cnpj"], "PJ")
    dps.find(f"{NS}infDPS/{NS}valores/{NS}vServPrest/{NS}vServ").text = "51.61"
    with pytest.raises(A.AssinaturaErro):
        A.verificar(dps)
    with pytest.raises(A.AssinaturaErro):
        A.verificar(puro)


def test_escrita_canonica_escapa_como_a_norma():
    e = X.E("urn:a", "r", versao='1"<&')
    X.sub(e, "urn:a", "t", "a<b>&c\r\n d")
    X.sub(e, "urn:b", "outro", "x").tail = "\n"
    X.sub(e, "urn:a", "vazio")
    puro = X.canonico(e)
    assert puro == b'<r xmlns="urn:a" versao="1&quot;&lt;&amp;"><t>a&lt;b&gt;&amp;c&#xD;\n d</t><outro xmlns="urn:b">x</outro>\n<vazio></vazio></r>'
    assert puro == _c14n_lxml(etree.fromstring(X.documento(e)), exclusiva=True)
    assert X.documento(e).startswith(b'<?xml version="1.0" encoding="UTF-8"?><r ')
    with pytest.raises(X.XmlErro):
        X.analisa(b"<aberto>")
    with pytest.raises(X.XmlErro):
        X.canonico(X.E("urn:a", "r", **{"{urn:x}attr": "1"}))


@pytest.mark.parametrize("perfil,exclusiva", [("sha256", True), ("sha1", False)])
def test_assinatura_pura_bate_com_a_canonicalizacao_da_lxml(cert, perfil, exclusiva):
    """O resumo e a assinatura que o programa grava são os que a lxml calcularia."""
    import base64
    import hashlib

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    raiz = D.montar(nota_simples())
    A.assinar(raiz, raiz[0].get("Id"), cert, perfil)
    lido = etree.fromstring(D.xml_bytes(raiz))
    ass = lido.find(f"{{{A.DSIG}}}Signature")
    h = hashlib.sha256 if perfil == "sha256" else hashlib.sha1
    esperado = base64.b64encode(h(_c14n_lxml(lido.find(f"{NS}infDPS"), exclusiva)).digest()).decode()
    assert ass.findtext(f".//{{{A.DSIG}}}DigestValue") == esperado
    valor = base64.b64decode(ass.findtext(f"{{{A.DSIG}}}SignatureValue"))
    cert.cert.public_key().verify(valor, _c14n_lxml(ass.find(f"{{{A.DSIG}}}SignedInfo"), exclusiva), padding.PKCS1v15(),
                                  hashes.SHA256() if perfil == "sha256" else hashes.SHA1())


# --- Simples Nacional: valores da LC 123, Anexos III, IV e V -----------------------------

def test_simples_formula_da_lei():
    # RBT12 = 500.000 no Anexo III: (500000 x 13,5% - 17640) / 500000 = 9,972%
    c = SN.calcular("III", Decimal("500000"))
    assert (c.faixa, c.nominal, c.deduzir) == (3, Decimal("13.50"), Decimal("17640"))
    assert c.efetiva == Decimal("9.97")
    assert c.iss_efetivo == Decimal("3.24")  # 9,972 x 32,5%
    assert c.tributos(Decimal("1000")) == Decimal("99.70")


def test_simples_limites_das_faixas():
    assert SN.calcular("III", Decimal("180000")).efetiva == Decimal("6.00")
    assert SN.calcular("III", Decimal("180000.01")).faixa == 2
    assert SN.calcular("III", Decimal("0")).efetiva == Decimal("6.00")
    assert SN.calcular("IV", Decimal("0")).efetiva == Decimal("4.50")
    assert SN.calcular("V", Decimal("0")).efetiva == Decimal("15.50")
    # contínua na troca de faixa: 360.000 dá o mesmo nas duas fórmulas
    assert SN.calcular("III", Decimal("360000")).efetiva == Decimal("8.60")
    assert SN.calcular("III", Decimal("360000.01")).efetiva == Decimal("8.60")


def test_simples_teto_do_iss_e_sublimite():
    # Nota do Anexo III: na 5ª faixa, efetiva acima de 14,92537% deixa o ISS fixo em 5%.
    c = SN.calcular("III", Decimal("3600000"))
    assert c.efetiva == Decimal("17.51") and c.iss_efetivo == Decimal("5.00")
    assert SN.calcular("III", Decimal("2000000")).iss_efetivo == Decimal("4.93")  # 14,718 x 33,5%
    assert SN.calcular("III", Decimal("4000000")).iss_efetivo is None  # 6ª faixa: ISS fora do Simples
    with pytest.raises(SN.SimplesErro):
        SN.calcular("III", Decimal("4800000.01"))


def test_simples_fator_r():
    assert SN.anexo_da_atividade("9", Decimal("28000"), Decimal("100000")) == "III"
    assert SN.anexo_da_atividade("9", Decimal("27999"), Decimal("100000")) == "V"
    assert SN.anexo_da_atividade("9", None, None) == "V"
    assert SN.anexo_da_atividade("7") == "III" and SN.anexo_da_atividade("13") == "IV"
    with pytest.raises(SN.SimplesErro):
        SN.anexo_da_atividade("IMP")


# --- DPS -----------------------------------------------------------------------------------

def test_id_da_dps():
    assert D.id_dps("4314902", CNPJ_TESTE, "1", 1) == "DPS431490221122233300018100001000000000000001"
    assert D.id_dps("4314902", CPF_TESTE, "12", 345) == "DPS431490210005299822472500012000000000000345"
    # o mesmo formato da nota real
    assert D.id_dps("2111300", REAL["emit_cnpj"], "3", 5306) == REAL["id_dps"]


def test_dps_mei_valida_no_esquema_oficial():
    n = nota_mei()
    assert D.validar(n) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    inf = raiz[0]
    assert inf.findtext(f"{NS}prest/{NS}regTrib/{NS}opSimpNac") == "2"
    assert inf.find(f"{NS}toma") is None
    assert inf.findtext(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}indTotTrib") == "0"
    assert inf.find(f"{NS}valores/{NS}trib/{NS}tribMun/{NS}pAliq") is None
    assert inf.findtext(f"{NS}dhEmi") == "2026-12-21T10:30:00-03:00"
    assert inf.findtext(f"{NS}IBSCBS/{NS}valores/{NS}trib/{NS}cClassTrib") == "000001"


def test_dps_simples_valida_no_esquema_oficial():
    n = nota_simples()
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    inf = raiz[0]
    assert inf.findtext(f"{NS}prest/{NS}regTrib/{NS}regApTribSN") == "1"
    assert inf.findtext(f"{NS}toma/{NS}CNPJ") == "11444777000161"
    assert inf.findtext(f"{NS}toma/{NS}end/{NS}endNac/{NS}CEP") == "90010000"
    assert inf.findtext(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}pTotTribSN") == "6.00"
    assert "\n" in inf.findtext(f"{NS}serv/{NS}cServ/{NS}xDescServ")


def test_dps_simples_com_retencao_e_descontos():
    n = nota_simples()
    n.trib.retencao_iss = "2"
    n.trib.aliquota_iss = Decimal("3.24")
    n.trib.ret_irrf = Decimal("22.50")
    n.trib.desconto_incondicionado = Decimal("100")
    assert D.impeditivos(D.validar(n)) == []
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    assert raiz[0].findtext(f"{NS}valores/{NS}trib/{NS}tribMun/{NS}pAliq") == "3.24"
    assert raiz[0].findtext(f"{NS}valores/{NS}trib/{NS}tribFed/{NS}vRetIRRF") == "22.50"


def test_dps_obra_e_evento():
    n = nota_simples()
    n.servico.codigo = "070201"
    n.servico.nbs = T.nbs_do_servico("070201")[0][0]
    n.trib.ind_op = "020201"
    n.trib.cclass, n.trib.cst = "200046", "200"
    assert any("obra" in str(p) for p in D.validar(n))
    n.servico.obra = D.Obra(endereco=D.Endereco("90010000", "Rua da Obra", "10", "", "Centro", "4314902"))
    assert D.impeditivos(D.validar(n)) == []
    assert D.conferir_esquema(D.montar(n)) == []
    n.servico.obra = D.Obra(codigo_obra="12.345.67890/12")
    assert D.conferir_esquema(D.montar(n)) == []

    e = nota_simples()
    e.servico.codigo = "120101"
    e.servico.nbs = T.nbs_do_servico("120101")[0][0]
    e.trib.ind_op = T.indops_do_servico("120101")[0]
    assert T.grupo_exigido("120101") == "atvEvento"
    assert any("evento" in str(p) for p in D.validar(e))
    e.servico.evento = D.Evento("Festival de Teste", dt.date(2026, 12, 19), dt.date(2026, 12, 20),
                                D.Endereco("90010000", "Praça Central", "S/N", "", "Centro", "4314902"))
    assert D.impeditivos(D.validar(e)) == []
    assert D.conferir_esquema(D.montar(e)) == []


def _regras(problemas):
    return {p.regra for p in problemas if p.regra}


def test_conferencia_aponta_as_regras_oficiais():
    n = nota_mei()
    n.trib.retencao_iss = "2"
    n.trib.aliquota_iss = Decimal("2")
    n.trib.ret_irrf = Decimal("1")
    n.trib.perc_tributos_sn = Decimal("6")
    n.servico.codigo_municipal = "001"
    assert {"E0583", "E0600", "E0676", "E0710", "E0313"} <= _regras(D.validar(n))

    s = nota_simples()
    s.trib.perc_tributos_sn = None
    s.trib.aliquota_iss = Decimal("2")  # sem retenção não informa alíquota
    s.tomador.documento = CNPJ_TESTE    # cliente igual ao emitente
    s.tomador.endereco = D.Endereco()
    assert {"E0625", "E0202"} <= _regras(D.validar(s))
    assert any("Tributos aproximados" in p.campo for p in D.validar(s))
    assert any("Cliente: CEP" in p.campo for p in D.validar(s))

    r = nota_simples()
    r.trib.retencao_iss = "2"
    assert "E0621" in _regras(D.validar(r))
    r.trib.aliquota_iss = Decimal("5.01")
    assert "E0595" in _regras(D.validar(r))


def test_servico_com_ibs_no_destino_exige_cliente_identificado():
    n = nota_mei()
    n.servico.codigo = "010101"
    n.servico.nbs = T.nbs_do_servico("010101")[0][0]
    n.trib.ind_op = "100301"  # incidência no endereço do adquirente
    textos = [str(p) for p in D.validar(n)]
    assert any("Identifique o cliente" in t and "E0239" in t for t in textos)
    # serviço presencial no estabelecimento do prestador: consumidor pode ficar sem identificação
    assert D.validar(nota_mei()) == []


def test_antes_de_outubro_de_2026_nao_leva_ibscbs():
    n = nota_mei()
    n.competencia = dt.date(2026, 9, 30)
    n.emissao = dt.datetime(2026, 9, 30, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
    n.servico.nbs = ""
    n.trib.ind_op = ""
    assert D.validar(n) == []
    raiz = D.montar(n)
    assert raiz[0].find(f"{NS}IBSCBS") is None
    assert D.conferir_esquema(raiz) == []


def test_regime_normal_sem_aliquotas_diz_o_que_falta():
    n = nota_mei()
    n.emitente.regime = D.NORMAL
    faltas = [str(p) for p in D.impeditivos(D.validar(n))]
    assert any("tributos federais" in f for f in faltas) and any("tributos municipais" in f for f in faltas)


def test_texto_do_usuario_nao_quebra_o_xml():
    n = nota_simples()
    n.servico.descricao = "Serviço <b>&\"especial\"</b> \x07 com ç e 日本"
    n.tomador.nome = "  João   &   Maria   Ltda  "
    raiz = D.montar(n)
    assert D.conferir_esquema(raiz) == []
    relido = etree.fromstring(D.xml_bytes(raiz))
    assert relido[0].findtext(f"{NS}toma/{NS}xNome") == "João & Maria Ltda"
    assert "\x07" not in relido[0].findtext(f"{NS}serv/{NS}cServ/{NS}xDescServ")
    assert D.xml_bytes(raiz).startswith(b'<?xml version="1.0" encoding="UTF-8"?><DPS xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02">')


def test_leiaute_novo_do_simples_fica_desligado_por_padrao():
    n = nota_simples()
    n.servico.ativ_sn = "9"
    padrao = D.xml_bytes(D.montar(n))
    assert b"cAtvSN" not in padrao and b"regApIBSCBSSN" not in padrao
    novo = D.xml_bytes(D.montar(n, D.Leiaute(simples_r4=True)))
    assert b"<cAtvSN>09</cAtvSN>" in novo and b"<regApIBSCBSSN>1</regApIBSCBSSN>" in novo


# --- leitura da NFS-e e cancelamento ---------------------------------------------------------

def test_le_nota_real():
    n = N.ler(AMOSTRA.read_bytes())
    assert n.chave == REAL["chave"] and len(n.chave) == 50
    assert n.numero == "1467" and n.situacao == "100"
    assert n.emitente.documento == REAL["emit_cnpj"] and n.emitente.nome == REAL["emit_nome"] and n.emitente.uf == "MA"
    assert n.tomador.documento == REAL["toma_doc"] and n.tomador.nome == REAL["toma_nome"] and n.tomador.municipio == "2111201"
    assert n.valor_servico == Decimal("51.60") and n.valor_liquido == Decimal("51.60")
    assert n.competencia == dt.date(2026, 3, 3) and n.regime == "3"
    assert n.servico_codigo == "250101" and n.ambiente == "1"
    with pytest.raises(ValueError):
        N.ler(b"<outra/>")


def test_pedido_de_cancelamento(cert):
    chave = "431490221" + CNPJ_TESTE + "0000000000001261200001" + "ABCD" + "1"  # formato da chave, com dados de teste
    assert len(chave) == 50
    assert EV.conferir_cancelamento(chave, CNPJ_TESTE, "1", "curto") != []
    assert EV.conferir_cancelamento(chave, CNPJ_TESTE, "1", "Valor digitado errado na emissão") == []
    raiz = EV.montar_cancelamento(chave, CNPJ_TESTE, "1", "Valor digitado errado na emissão", "2")
    assert raiz[0].get("Id") == "PRE" + chave + "101101" and len(raiz[0].get("Id")) == 59
    A.assinar(raiz, raiz[0].get("Id"), cert)
    assert EV.conferir_esquema(raiz) == []
    A.verificar(etree.fromstring(D.xml_bytes(raiz)))
