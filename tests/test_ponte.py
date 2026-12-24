"""Ponte do aplicativo: as mesmas operações que a tela do celular chama."""
from __future__ import annotations

import base64
import json
from decimal import Decimal

import pytest

from notadireta import banco as B, certificado, consultas, dps as D, ponte as P
from tests.conftest import CNPJ_TESTE, SENHA_TESTE


@pytest.fixture(autouse=True)
def _sem_internet(monkeypatch):
    monkeypatch.setattr(consultas, "INTERNET", False)


@pytest.fixture
def ponte(emissor):
    emissor.banco.salvar_servico({"apelido": "Corte de cabelo", "codigo": "060101", "descricao": "Corte de cabelo masculino", "valor": "60.00"})
    P.iniciar(emissor=emissor)
    return emissor


def chama(metodo, **argumentos):
    r = json.loads(P.chamar(metodo, json.dumps(argumentos)))
    assert r["ok"], r
    return r["dado"]


def falha(metodo, **argumentos):
    r = json.loads(P.chamar(metodo, json.dumps(argumentos)))
    assert not r["ok"], r
    return r


FORM = {
    "sem_cliente": True,
    "servico": {"codigo": "060101", "descricao": "Corte de cabelo"},
    "valor": "60,00",
}


def test_estado_e_configuracao(ponte):
    e = chama("estado")
    assert e["configurado"] and e["teste"] and e["empresa"]["cidade"] == "Porto Alegre - RS"
    assert e["certificado"]["tem"] and e["certificado"]["tipo"] == "e-CNPJ" and e["certificado"]["situacao"] == "ok"
    assert [m["codigo"] for m in e["motivos_cancelamento"]] == ["1", "2", "9"]


def test_primeira_vez_sem_nada(cert, governo, tmp_path):
    from notadireta import emissao as E

    em = E.Emissor(B.Banco())  # sem empresa e sem certificado
    P.iniciar(emissor=em)
    e = chama("estado")
    assert not e["configurado"] and e["falta"] == ["os dados da empresa", "o certificado digital"]
    assert e["empresa"] is None and not e["certificado"]["tem"]
    assert not chama("conferir", nota=FORM)["pode_emitir"]
    em.banco.fechar()


def test_salvar_empresa_valida_e_pede_confirmacao_de_producao(ponte):
    assert "CNPJ válido" in falha("salvar_empresa", dados={"documento": "123", "nome": "X", "municipio": "4314902"})["erro"]
    dados = {"documento": CNPJ_TESTE, "nome": "Salão Bela Vista", "regime": "SIMPLES", "municipio": "4314902",
             "serie": "2", "rbt12": "500.000,00", "ambiente": "1"}
    assert chama("salvar_empresa", dados=dados) == {"confirmar_producao": True}
    assert chama("estado")["teste"]  # nada mudou sem a confirmação
    e = chama("salvar_empresa", dados=dados, confirmar_producao=True)
    assert not e["teste"] and e["empresa"]["regime"] == "SIMPLES" and e["empresa"]["serie"] == "2" and e["rbt12"] == "500.000,00"
    linhas = chama("simular_simples", rbt12="500.000,00", folha12="150.000,00")["linhas"]
    assert linhas[0] == "Anexo III: 3ª faixa, alíquota efetiva de 9,97 %, ISS de 3,24 %"
    assert "Fator R: 30,00 %" in linhas[3] and "Anexo III" in linhas[3]


def test_certificado_pela_ponte(ponte, pfx_bytes):
    b64 = base64.b64encode(pfx_bytes).decode()
    assert "senha" in falha("guardar_certificado", arquivo_b64=b64, senha="errada")["erro"]
    e = chama("guardar_certificado", arquivo_b64=b64, senha=SENHA_TESTE)
    assert e["certificado"]["titular"] == "EMPRESA DE TESTE LTDA" and e["sugestao_cnpj"] == "11.222.333/0001-81"
    assert certificado.ha_guardado()
    assert not chama("remover_certificado")["certificado"]["tem"]


def test_cofre_do_aparelho_substitui_a_protecao_do_windows(pfx_bytes, monkeypatch):
    """No Android a proteção vem do cofre do aparelho; aqui um cofre simulado prova a troca."""
    chamadas = []
    monkeypatch.setattr(certificado, "_cofre", None)
    certificado.usar_cofre(lambda d: chamadas.append("p") or bytes(reversed(d)), lambda d: chamadas.append("d") or bytes(reversed(d)))
    certificado.guardar(pfx_bytes, SENHA_TESTE)
    assert (certificado.marca.pasta_dados() / "certificado.bin").read_bytes() == bytes(reversed(pfx_bytes))
    assert certificado.abrir_guardado().documento == CNPJ_TESTE and chamadas == ["p", "p", "d", "d"]
    certificado.usar_cofre(lambda d: d, lambda d: (_ for _ in ()).throw(RuntimeError("chave apagada")))
    with pytest.raises(certificado.CertificadoErro, match="Cadastre o certificado de novo"):
        certificado.abrir_guardado()


def test_buscas(ponte):
    assert chama("buscar_municipios", texto="porto aleg")[0] == {"codigo": "4314902", "nome": "Porto Alegre - RS"}
    assert chama("buscar_servicos", texto="cabelo")[0]["formatado"] == "06.01.01"
    d = chama("detalhes_servico", codigo="140101")
    assert [o["codigo"] for o in d["onde"]] == ["050101", "050102"] and d["onde"][0]["nome"].startswith("No meu endereço")
    assert len(d["nbs"]) > 5 and d["sugestao"]["cclass"] == "000001"
    assert "não encontrado" in falha("detalhes_servico", codigo="999999")["erro"]
    assert chama("buscar_cep", cep="90010000") is None  # sem internet: a tela pede para digitar


def test_conferir_mostra_resumo_e_pendencias(ponte):
    vazio = chama("conferir", nota={})
    assert vazio["problemas"] == [] and not vazio["pode_emitir"]  # sem cobrança antes de começar
    # Data fixa em 2026: o limite do MEI muda em 2027 (ver tests/test_reforma.py).
    r = chama("conferir", nota={**FORM, "data": "2026-12-15"})
    assert r["pode_emitir"] and r["valor"] == "R$ 60,00" and r["problemas"] == [] and r["liquido"] == ""
    assert "MEI não destaca imposto" in r["tributos"][0] and "R$ 81.000,00" in r["tributos"][1]
    assert r["classificacao"] == {"nbs": "126021000", "ind_op": "030101", "cclass": "000001"}
    # serviço com imposto na cidade do cliente: exige cliente com endereço
    r = chama("conferir", nota={**FORM, "servico": {"codigo": "010101", "descricao": "Sistema"}})
    assert not r["pode_emitir"] and "E0239" in r["motivo_endereco"]
    assert any("Identifique o cliente" in p["texto"] for p in r["problemas"])
    # passar do limite do MEI avisa
    r = chama("conferir", nota={**FORM, "valor": "90.000,00", "data": "2026-12-15"})
    assert "limite do MEI" in r["alerta"]


def test_emitir_listar_e_pdf(ponte, governo):
    r = chama("emitir", nota=FORM)
    assert r["ok"] and r["situacao"] == B.AUTORIZADA and r["numero"] == "1" and r["teste"] and r["valor"] == "R$ 60,00"
    assert r["cliente"] == "Consumidor não identificado" and len(r["chave"]) == 50
    lista = chama("notas")
    assert len(lista) == 1 and lista[0]["nome_situacao"] == "Emitida" and lista[0]["valor"] == "R$ 60,00"
    pdf = chama("arquivo_pdf", id=r["id"])
    assert pdf["nome"].endswith(".pdf") and open(pdf["caminho"], "rb").read(5) == b"%PDF-"
    xml = chama("arquivo_xml", id=r["id"])
    assert open(xml["caminho"], "rb").read().startswith(b"<?xml")
    detalhe = chama("nota", id=r["id"])
    assert detalhe["chave"] == r["chave"] and detalhe["formulario"]["servico"]["codigo"] == "060101"
    assert detalhe["formulario"]["valor"] == "60,00"
    assert "apagar" in falha("apagar_nota", id=r["id"])["erro"]


def test_recusa_traz_motivo_e_orientacao(ponte, governo):
    governo.falha = "rejeita"
    r = chama("emitir", nota=FORM)
    assert not r["ok"] and r["situacao"] == B.REJEITADA and r["mensagens"][0].startswith("E0160")
    assert "Minha empresa" in r["dicas"][0]
    assert chama("nota", id=r["id"])["dicas"] == r["dicas"]
    r2 = chama("emitir", nota=FORM, id=r["id"])
    assert r2["ok"] and r2["id"] == r["id"] and len(chama("notas")) == 1


def test_sem_resposta_conferir_e_cancelar(ponte, governo):
    governo.falha = "cai_depois"
    r = chama("emitir", nota=FORM)
    assert r["situacao"] == B.INCERTA and not r["ok"]
    r2 = chama("resolver", id=r["id"])
    assert r2["ok"] and governo.envios == 1
    assert not chama("cancelar", id=r["id"], motivo="1", texto="curto")["ok"]
    c = chama("cancelar", id=r["id"], motivo="1", texto="Valor digitado errado na emissão")
    assert c["ok"] and c["situacao"] == B.CANCELADA and chama("notas")[0]["nome_situacao"] == "Cancelada"


def test_dados_invalidos_viram_rascunho_e_voltam_ao_formulario(ponte, governo):
    r = chama("emitir", nota={**FORM, "valor": ""})
    assert not r["ok"] and r["situacao"] == B.RASCUNHO and governo.envios == 0
    assert any(p["campo"] == "Valor" for p in r["problemas"])
    rascunho = chama("salvar_rascunho", nota={**FORM, "valor": "45"}, id=r["id"])
    assert rascunho["id"] == r["id"] and chama("nota", id=r["id"])["formulario"]["valor"] == "45,00"
    chama("apagar_nota", id=r["id"])
    assert chama("notas") == []


def test_cliente_com_endereco_vai_para_a_nota_e_para_o_cadastro(ponte, governo):
    cliente = {"documento": "11.444.777/0001-61", "nome": "Padaria Pão Quente Ltda", "email": "contato@padaria.example",
               "endereco": {"cep": "90010-000", "logradouro": "Rua dos Andradas", "numero": "100", "bairro": "Centro Histórico", "municipio": "4314902"}}
    r = chama("emitir", nota={**FORM, "sem_cliente": False, "cliente": cliente})
    assert r["ok"] and r["cliente"] == "Padaria Pão Quente Ltda"
    salvos = chama("clientes", busca="padaria")
    assert len(salvos) == 1 and salvos[0]["endereco"]["cidade"] == "Porto Alegre - RS" and salvos[0]["tipo"] == "CNPJ"
    assert chama("nota", id=r["id"])["formulario"]["cliente"]["endereco"]["cep_formatado"] == "90010-000"
    assert "inválido" in falha("salvar_cliente", cliente={"documento": "123", "nome": "X"})["erro"]
    chama("apagar_cliente", id=salvos[0]["id"])
    assert chama("clientes") == []


def test_servicos_salvos(ponte):
    assert "nome" in falha("salvar_servico", servico={"codigo": "060101"})["erro"]
    novo = chama("salvar_servico", servico={"apelido": "Conserto de computador", "codigo": "140101", "valor": "180"})
    lista = chama("servicos")
    s = next(x for x in lista if x["id"] == novo["id"])
    assert s["ind_op"] == "050101" and len(s["nbs"]) == 9 and s["valor_formatado"] == "R$ 180,00" and s["formatado"] == "14.01.01"
    chama("apagar_servico", id=novo["id"])
    assert len(chama("servicos")) == 1


def test_simples_com_retencao_pela_ponte(ponte, governo):
    em = ponte.banco.emitente()
    em.regime = D.SIMPLES
    ponte.banco.gravar_emitente(em)
    ponte.banco.gravar("rbt12", Decimal("500000"))
    cliente = {"documento": "11.444.777/0001-61", "nome": "Cliente S.A.",
               "endereco": {"cep": "90010000", "logradouro": "Rua A", "numero": "1", "bairro": "Centro", "municipio": "4314902"}}
    form = {**FORM, "sem_cliente": False, "cliente": cliente, "valor": "1.000,00", "iss_retido": True}
    r = chama("conferir", nota=form)
    assert r["pode_emitir"] and r["liquido"] == "R$ 967,60"
    assert "Anexo III" in r["tributos"][0] and "R$ 99,70" in r["tributos"][0] and "3,24 %" in r["tributos"][1]
    assert chama("emitir", nota=form)["ok"]


def test_porta_recusa_operacao_desconhecida_e_nao_vaza_excecao(ponte, monkeypatch):
    assert "desconhecida" in falha("apagar_tudo")["erro"]
    assert "desconhecida" in falha("_nota")["erro"]  # método interno não é alcançável pela tela
    assert not json.loads(P.chamar("estado", "[1, 2]"))["ok"]
    monkeypatch.setattr(P.Ponte, "estado", lambda self: 1 / 0)
    r = json.loads(P.chamar("estado"))
    assert not r["ok"] and "inesperado" in r["erro"] and "ZeroDivisionError" in r["detalhe"]


def test_autoteste_do_aplicativo(ponte, monkeypatch):
    r = chama("autoteste")
    assert r["tudo_certo"], r
    nomes = [i["item"] for i in r["itens"]]
    assert nomes == ["Banco de dados", "Tabelas oficiais", "Conferência do formato da nota", "Proteção do certificado", "Assinatura digital", "Geração do PDF"]
    assert all(i["ok"] for i in r["itens"])
    # uma peça quebrada aparece como falha, sem derrubar as outras
    monkeypatch.setattr(certificado, "proteger", lambda d: d[:-1])
    r = chama("autoteste")
    quebrado = next(i for i in r["itens"] if i["item"] == "Proteção do certificado")
    assert not r["tudo_certo"] and quebrado["ok"] is False and quebrado["detalhe"]
    assert next(i for i in r["itens"] if i["item"] == "Geração do PDF")["ok"]


def test_demonstracao_e_marcada_e_o_certificado_de_mentira_so_existe_nela(ponte, governo):
    assert chama("estado")["demonstracao"] is False
    assert "demonstração" in falha("certificado_demonstracao")["erro"]
    ponte._transporte = governo  # como a demonstração faz: o governo simulado é o transporte do emissor
    P.iniciar(emissor=ponte, demonstracao=True)
    e = chama("certificado_demonstracao")
    assert e["demonstracao"] and e["certificado"]["titular"] == "CERTIFICADO DE DEMONSTRACAO"
    assert e["certificado"]["documento"] == "11.222.333/0001-81"
    assert chama("testar_conexao")["texto"].startswith("Demonstração: governo simulado.")
    r = chama("emitir", nota=FORM)
    assert r["ok"] and r["demonstracao"] is True


# --- regime descoberto pelo CNPJ ---------------------------------------------------------------

def _cadastro(**troca) -> dict:
    """Resposta do cadastro público de CNPJ, no formato que a consulta lê."""
    return {"razao_social": "EMPRESA DE TESTE LTDA", "opcao_pelo_mei": False, "opcao_pelo_simples": False,
            "descricao_situacao_cadastral": "ATIVA", "regime_tributario": [], **troca}


@pytest.mark.parametrize("cadastro, regime, trecho", [
    (_cadastro(opcao_pelo_mei=True, opcao_pelo_simples=True), "MEI", "indica MEI"),
    (_cadastro(opcao_pelo_simples=True), "SIMPLES", "Simples Nacional"),
    # o Simples de hoje vale mais que uma declaração antiga pelo lucro presumido
    (_cadastro(opcao_pelo_simples=True, regime_tributario=[{"ano": 2022, "forma_de_tributacao": "LUCRO PRESUMIDO"}]), "SIMPLES", "Simples Nacional"),
    (_cadastro(regime_tributario=[{"ano": 2023, "forma_de_tributacao": "LUCRO PRESUMIDO"}, {"ano": 2024, "forma_de_tributacao": "LUCRO REAL"}]), "REAL", "2024"),
    # vale o ano mais recente, em qualquer ordem
    (_cadastro(regime_tributario=[{"ano": 2024, "forma_de_tributacao": "LUCRO PRESUMIDO"}, {"ano": 2022, "forma_de_tributacao": "LUCRO REAL"}]), "NORMAL", "2024"),
    (_cadastro(), "NORMAL", "sem dizer se é Lucro Presumido ou Lucro Real"),
    (_cadastro(regime_tributario=[{"ano": 2024, "forma_de_tributacao": "IMUNE DO IRPJ"}]), "NORMAL", "sem dizer"),
    (_cadastro(opcao_pelo_mei=None, opcao_pelo_simples=None), "", ""),
    (_cadastro(opcao_pelo_mei=None, opcao_pelo_simples=None, regime_tributario="estranho"), "", ""),
])
def test_descobre_o_regime_pelo_cadastro_do_cnpj(monkeypatch, cadastro, regime, trecho):
    from notadireta import banco as B, consultas, emissao as E

    P.iniciar(emissor=E.Emissor(B.Banco()))
    monkeypatch.setattr(consultas, "_json", lambda url: cadastro if "/api/cnpj/v1/11222333000181" in url else None)
    r = json.loads(P.chamar("buscar_cnpj", json.dumps({"cnpj": "11.222.333/0001-81"})))
    assert r["ok"] and r["dado"]["regime"] == regime and trecho in r["dado"]["regime_motivo"], r
    if regime in ("REAL", "NORMAL") and "20" in trecho:
        assert "Confira" in r["dado"]["regime_motivo"]     # declaração é de ano anterior: sempre pede conferência
