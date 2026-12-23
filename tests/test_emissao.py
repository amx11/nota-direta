"""Fluxo de emissão contra um governo simulado: sucesso, recusa, falta de
resposta (sem nota em dobro), cancelamento, banco e transporte."""
from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
from decimal import Decimal

import pytest
from lxml import etree

from notadireta import assinatura as A, banco as B, dps as D, emissao as E, sefin as S
from tests.conftest import CNPJ_TESTE, nota_mei, nota_simples

NS = "{http://www.sped.fazenda.gov.br/nfse}"


def _nova(emissor, valor="80.00"):
    n = emissor.nova_nota()
    n.servico = D.Servico(codigo="060101", descricao="Corte de cabelo")
    n.valor = Decimal(valor)
    return n


def test_emite_e_guarda(emissor, governo):
    r = emissor.emitir(_nova(emissor))
    assert r.ok and r.situacao == B.AUTORIZADA and r.numero_nfse == "1" and len(r.chave) == 50
    reg = emissor.banco.nota(r.nota_id)
    assert reg["situacao"] == B.AUTORIZADA and reg["chave"] == r.chave and reg["numero"] == 1
    # o que foi enviado está assinado, válido no esquema e com a classificação preenchida sozinha
    enviado = etree.fromstring(bytes(reg["xml_dps"]))
    A.verificar(enviado)
    assert D.conferir_esquema(enviado) == []
    assert enviado[0].findtext(f"{NS}serv/{NS}cServ/{NS}cNBS") == "126021000"
    assert enviado[0].findtext(f"{NS}IBSCBS/{NS}cIndOp") == "030101"
    assert enviado[0].findtext(f"{NS}tpAmb") == "2"
    # cópia do XML do governo em arquivo
    arq = emissor.exportar_xml(r.nota_id)
    assert arq.exists() and arq.name.startswith("TESTE_NFSe_1_") and arq.read_bytes() == bytes(reg["xml_nfse"])


def test_numeracao_segue_e_nao_repete(emissor):
    numeros = [emissor.banco.nota(emissor.emitir(_nova(emissor)).nota_id)["numero"] for _ in range(3)]
    assert numeros == [1, 2, 3]
    emissor.banco.gravar("numero_inicial_2", 500)
    assert emissor.banco.nota(emissor.emitir(_nova(emissor)).nota_id)["numero"] == 500


def test_dados_incompletos_viram_rascunho_sem_enviar(emissor, governo):
    n = _nova(emissor)
    n.valor = Decimal("0")
    r = emissor.emitir(n)
    assert not r.ok and r.situacao == B.RASCUNHO and governo.envios == 0
    assert any(p.campo == "Valor" for p in r.problemas)
    # corrigido, reaproveita o mesmo registro e o mesmo número
    n.valor = Decimal("10")
    r2 = emissor.emitir(n, r.nota_id)
    assert r2.ok and r2.nota_id == r.nota_id and emissor.banco.nota(r2.nota_id)["numero"] == 1


def test_recusa_do_governo_mostra_o_motivo_e_permite_corrigir(emissor, governo):
    governo.falha = "rejeita"
    n = _nova(emissor)
    r = emissor.emitir(n)
    assert not r.ok and r.situacao == B.REJEITADA
    assert r.mensagens == ["E0160 - Opção do Simples Nacional não confere com o cadastro."]
    assert emissor.banco.nota(r.nota_id)["mensagens"].startswith("E0160")
    r2 = emissor.emitir(n, r.nota_id)
    assert r2.ok and r2.nota_id == r.nota_id
    assert len(emissor.banco.notas()) == 1


def test_sem_resposta_depois_de_gerada_nao_duplica(emissor, governo):
    """O governo gerou a nota mas a resposta se perdeu: conferir acha a nota, sem reenviar."""
    governo.falha = "cai_depois"
    r = emissor.emitir(_nova(emissor))
    assert not r.ok and r.situacao == B.INCERTA and governo.envios == 1
    r2 = emissor.resolver(r.nota_id)
    assert r2.ok and r2.situacao == B.AUTORIZADA and governo.envios == 1
    assert len(governo.notas) == 1 and r2.chave == list(governo.notas.values())[0][0]
    # emitir de novo sobre o mesmo registro não cria outra
    r3 = emissor.emitir(_nova(emissor), r.nota_id)
    assert not r3.ok and governo.envios == 1


def test_sem_resposta_antes_de_chegar_reenvia_a_mesma_dps(emissor, governo):
    governo.falha = "cai_antes"
    r = emissor.emitir(_nova(emissor))
    assert r.situacao == B.INCERTA and len(governo.notas) == 0
    enviado_antes = bytes(emissor.banco.nota(r.nota_id)["xml_dps"])
    r2 = emissor.resolver(r.nota_id)
    assert r2.ok and governo.envios == 2 and len(governo.notas) == 1
    assert bytes(emissor.banco.nota(r.nota_id)["xml_dps"]) == enviado_antes
    assert ("GET", f"/API/SefinNacional/dps/{emissor.banco.nota(r.nota_id)['id_dps']}") in governo.chamadas


def test_emitir_sobre_nota_incerta_confere_em_vez_de_reenviar(emissor, governo):
    governo.falha = "cai_depois"
    r = emissor.emitir(_nova(emissor))
    r2 = emissor.emitir(_nova(emissor), r.nota_id)
    assert r2.ok and governo.envios == 1 and len(governo.notas) == 1


def test_dps_ja_usada_busca_a_nota_existente(emissor, governo):
    """Rejeição E0014 (numeração já virou nota) não pode ficar como recusa."""
    r = emissor.emitir(_nova(emissor))
    reg = emissor.banco.nota(r.nota_id)
    emissor.banco.atualizar_nota(r.nota_id, situacao=B.ENVIANDO, chave="", numero_nfse="", xml_nfse=None)
    governo.notas_backup = dict(governo.notas)
    # simula a consulta por DPS falhando em achar na 1ª vez: força o caminho do reenvio
    original = governo.notas
    governo.notas = {}
    chave_real = original[reg["id_dps"]][0]

    def transporte(metodo, url, corpo, cab):
        if metodo == "POST" and url.endswith("/nfse"):
            governo.notas = original
        return governo(metodo, url, corpo, cab)

    emissor._cliente = S.Cliente(emissor.certificado(), S.HOMOLOGACAO, transporte=transporte)
    r2 = emissor.resolver(r.nota_id)
    assert r2.ok and r2.chave == chave_real


def test_cancelamento(emissor, governo):
    r = emissor.emitir(_nova(emissor))
    curto = emissor.cancelar(r.nota_id, "1", "errei")
    assert not curto.ok and emissor.banco.nota(r.nota_id)["situacao"] == B.AUTORIZADA
    governo.falha = "rejeita_evento"
    recusado = emissor.cancelar(r.nota_id, "1", "Valor digitado errado na emissão")
    assert not recusado.ok and "E0840" in recusado.mensagens[0]
    assert emissor.banco.nota(r.nota_id)["situacao"] == B.AUTORIZADA
    ok = emissor.cancelar(r.nota_id, "1", "Valor digitado errado na emissão")
    assert ok.ok and emissor.banco.nota(r.nota_id)["situacao"] == B.CANCELADA
    pedido = etree.fromstring(governo.eventos[r.chave])
    A.verificar(pedido)
    assert pedido[0].findtext(f"{NS}chNFSe") == r.chave
    assert not emissor.cancelar(r.nota_id, "1", "Valor digitado errado na emissão").ok


def test_simples_preenche_percentual_pelo_faturamento(emissor):
    em = emissor.banco.emitente()
    em.regime = D.SIMPLES
    emissor.banco.gravar_emitente(em)
    emissor.banco.gravar("rbt12", Decimal("500000"))
    n = _nova(emissor)
    r = emissor.emitir(n)
    assert r.ok
    enviado = etree.fromstring(bytes(emissor.banco.nota(r.nota_id)["xml_dps"]))
    # 06.01 é atividade 7 (Anexo III): (500000 x 13,5% - 17640) / 500000 = 9,97%
    assert enviado[0].findtext(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}pTotTribSN") == "9.97"
    assert enviado[0].findtext(f"{NS}prest/{NS}regTrib/{NS}opSimpNac") == "3"


def test_simples_sem_faturamento_pede_o_percentual(emissor, governo):
    em = emissor.banco.emitente()
    em.regime = D.SIMPLES
    emissor.banco.gravar_emitente(em)
    r = emissor.emitir(_nova(emissor))
    assert not r.ok and governo.envios == 0
    assert any("Tributos aproximados" in p.campo for p in r.problemas)


def test_cliente_e_salvo_depois_da_emissao(emissor):
    n = _nova(emissor)
    n.tomador = nota_simples().tomador
    assert emissor.emitir(n).ok
    clientes = emissor.banco.clientes("teste")
    assert len(clientes) == 1 and clientes[0][1].endereco.municipio == "4314902"
    # emitir de novo para o mesmo cliente não duplica o cadastro
    n2 = _nova(emissor)
    n2.tomador = nota_simples().tomador
    assert emissor.emitir(n2).ok and len(emissor.banco.clientes()) == 1


def test_certificado_de_outra_empresa_avisa_mas_envia(emissor, governo):
    em = emissor.banco.emitente()
    em.documento = "11444777000161"
    emissor.banco.gravar_emitente(em)
    n = _nova(emissor)
    assert any(p.aviso and p.campo == "Certificado digital" for p in emissor.conferir(n))
    assert emissor.emitir(n).ok


# --- banco ---------------------------------------------------------------------------------

def test_nota_vai_e_volta_do_banco():
    n = nota_simples()
    n.trib.aliquota_iss = Decimal("3.24")
    n.servico.obra = D.Obra(codigo_obra="123", endereco=D.Endereco(cep="90010000"))
    n.servico.evento = D.Evento("Feira", dt.date(2026, 1, 2), dt.date(2026, 1, 3))
    n.substitui = D.Substituicao("1" * 50, "99", "Motivo de teste com texto")
    volta = B.nota_de_texto(B.nota_para_texto(n))
    assert volta == n
    assert B.nota_de_texto('{"campo_de_versao_futura": 1, "valor": {"$dec": "5.00"}}').valor == Decimal("5.00")


def test_banco_clientes_servicos_e_totais(emissor):
    b = emissor.banco
    ident = b.salvar_servico({"apelido": "Corte", "codigo": "060101", "descricao": "Corte de cabelo", "valor": "50.00"})
    assert b.servico(ident)["cclass"] == "000001" and len(b.servicos()) == 1
    b.salvar_servico({"apelido": "Corte e barba", "codigo": "060101"}, ident)
    assert b.servicos()[0]["apelido"] == "Corte e barba"
    b.apagar_servico(ident)
    assert b.servicos() == []
    for valor in ("100.00", "250.50"):
        n = _nova(emissor, valor)
        n.competencia = dt.date.today()
        assert emissor.emitir(n).ok
    hoje = dt.date.today()
    assert b.total_do_mes("2", hoje.year, hoje.month) == Decimal("350.50")
    assert b.total_do_ano("2", hoje.year) == Decimal("350.50")
    assert b.total_do_mes("1", hoje.year, hoje.month) == Decimal("0")
    # nota emitida não pode ser apagada
    assert not b.apagar_nota(b.notas()[0]["id"]) and len(b.notas()) == 2


# --- transporte ------------------------------------------------------------------------------

def test_compactacao_ida_e_volta():
    xml = "<a>ç</a>".encode("utf-8")
    assert S.descompacta(S.compacta(xml)) == xml
    assert gzip.decompress(base64.b64decode(S.compacta(xml))) == xml
    with pytest.raises(S.SefinErro):
        S.descompacta("isto-nao-e-gzip")


def _cliente_com(resposta: S.Resposta, cert):
    return S.Cliente(cert, S.HOMOLOGACAO, transporte=lambda *a: resposta)


@pytest.mark.parametrize(
    "status, corpo, classe, trecho",
    [
        (400, {"erros": [{"codigo": "E0004", "descricao": "Id inválido"}, {"codigo": "E0010", "descricao": "Série fora da faixa"}]}, S.Rejeicao, "E0010"),
        (403, {}, S.SefinErro, "certificado"),
        (500, {}, S.SemConexao, "erro 500"),
        (429, {}, S.SemConexao, "aguardar"),
        (201, {"chaveAcesso": "x"}, S.SefinErro, "sem a nota"),
    ],
)
def test_respostas_de_erro_do_governo(cert, status, corpo, classe, trecho):
    cli = _cliente_com(S.Resposta(status, json.dumps(corpo).encode()), cert)
    with pytest.raises(classe) as e:
        cli.emitir(b"<DPS/>")
    assert trecho in str(e.value)
    if classe is S.Rejeicao:
        assert [m.codigo for m in e.value.mensagens] == ["E0004", "E0010"]


def test_enderecos_oficiais_e_troca(cert):
    assert S.Cliente(cert, S.PRODUCAO).enderecos["sefin"] == "https://sefin.nfse.gov.br/v2"
    assert S.Cliente(cert, S.HOMOLOGACAO).enderecos["sefin"].startswith("https://sefin.producaorestrita.nfse.gov.br")
    outro = S.Cliente(cert, S.PRODUCAO, enderecos={"sefin": "https://exemplo.gov.br/x/"})
    assert outro.enderecos["sefin"] == "https://exemplo.gov.br/x" and outro.enderecos["adn"] == "https://adn.nfse.gov.br"
    with pytest.raises(ValueError):
        S.Cliente(cert, "3")


def test_producao_e_homologacao_tem_numeracao_separada(emissor, governo):
    assert emissor.emitir(_nova(emissor)).ok
    emissor.banco.gravar("ambiente", "1")
    emissor._cliente = S.Cliente(emissor.certificado(), S.PRODUCAO, transporte=governo)
    r = emissor.emitir(_nova(emissor))
    reg = emissor.banco.nota(r.nota_id)
    assert r.ok and reg["ambiente"] == "1" and reg["numero"] == 1
    assert etree.fromstring(bytes(reg["xml_dps"]))[0].findtext(f"{NS}tpAmb") == "1"
    assert emissor.exportar_xml(r.nota_id).name.startswith("NFSe_")
