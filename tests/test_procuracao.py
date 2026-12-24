"""Emissão por procuração: o serviço que assina em nome do cliente e o lado do aplicativo.

O que estes testes protegem: o certificado da procuradora só assina documento
do CNPJ dono da conta, sem assinatura prévia e dentro do esquema oficial.
"""
from __future__ import annotations

import base64
import gzip
import json
import threading
import urllib.request

import pytest
from lxml import etree

from notadireta import assinatura as A, banco as B, dps as D, emissao as E, eventos, ponte as P, remoto, sefin as S
from notadireta.certificado import carregar_pfx
from notadireta.servidor import guarda as G, porta, servico as SV
from tests.conftest import CNPJ_TESTE, NS, SENHA_TESTE, GovernoSimulado, cria_pfx, nota_mei, nota_simples

PROCURADORA = "11444777000161"
OUTRO = "12345678000195"
ENDERECO = "https://servico.exemplo"


class GovernoComProcuracao(GovernoSimulado):
    """Como o governo de verdade (regra E0718): aceita a assinatura do próprio emitente
    ou de quem tem procuração dele; o resto recusa."""

    def __init__(self):
        super().__init__()
        self.procuracoes: set[tuple[str, str]] = set()   # (CNPJ de quem assina, CNPJ do emitente)
        self.assinantes: list[str] = []

    def __call__(self, metodo, url, corpo, cabecalhos):
        if metodo == "POST" and url.endswith("/nfse"):
            from notadireta.certificado import _documento_do_certificado

            xml = gzip.decompress(base64.b64decode(json.loads(corpo)["dpsXmlGZipB64"]))
            raiz = etree.fromstring(xml)
            assinante = _documento_do_certificado(A.verificar(raiz))[0]
            emitente = raiz.findtext(f"{{{NS}}}infDPS/{{{NS}}}prest/{{{NS}}}CNPJ")
            self.assinantes.append(assinante)
            if assinante != emitente and (assinante, emitente) not in self.procuracoes:
                self.chamadas.append((metodo, "/nfse"))
                return self._resp(400, {"erros": [{"codigo": "E0718", "descricao": "Assinatura sem representação válida."}]})
        return super().__call__(metodo, url, corpo, cabecalhos)


@pytest.fixture
def governo():
    g = GovernoComProcuracao()
    g.procuracoes.add((PROCURADORA, CNPJ_TESTE))
    return g


@pytest.fixture
def servico(governo):
    guarda = G.Guarda()
    cert = carregar_pfx(cria_pfx(cnpj=PROCURADORA, nome="PROCURADORA DE TESTE LTDA"), SENHA_TESTE)
    guarda.nova_conta(CNPJ_TESTE, "Fulano de Tal MEI")
    yield SV.Servico(guarda, cert, transporte=governo)
    guarda.fechar()


@pytest.fixture
def chave(servico):
    return servico.guarda.ativar(CNPJ_TESTE, servico.guarda.novo_codigo(CNPJ_TESTE), "teste")


def pede(servico, metodo, caminho, dado=None, chave="", **consulta):
    corpo = json.dumps(dado).encode() if dado is not None else b""
    return servico.atender(metodo, caminho, consulta, corpo, f"Bearer {chave}" if chave else "")


def dps_sem_assinatura(nota=None) -> bytes:
    return D.xml_bytes(D.montar(nota or nota_mei()))


def envia(servico, chave, xml, ambiente="2"):
    return pede(servico, "POST", "/v1/nfse", {"ambiente": ambiente, "xml": S.compacta(xml)}, chave)


# --- o serviço --------------------------------------------------------------------------

def test_assina_com_o_certificado_da_procuradora_e_o_governo_aceita(servico, chave, governo):
    status, r = envia(servico, chave, dps_sem_assinatura())
    assert status == 200 and len(r["chave"]) == 50
    assert governo.assinantes == [PROCURADORA]
    assert b"NFSe" in S.descompacta(r["xml"])
    ultimo = servico.guarda.registros(CNPJ_TESTE)[0]
    assert ultimo["acao"] == "emitir" and ultimo["resultado"] == "autorizada" and len(ultimo["resumo_xml"]) == 64


def test_sem_procuracao_o_governo_recusa_e_o_motivo_chega_inteiro(servico, chave, governo):
    governo.procuracoes.clear()
    status, r = envia(servico, chave, dps_sem_assinatura())
    assert status == 422 and r["erro"] == "rejeicao" and r["mensagens"][0]["codigo"] == "E0718"


def test_nao_assina_nota_de_outro_cnpj(servico, chave, governo):
    n = nota_mei()
    n.emitente.documento = OUTRO
    status, r = envia(servico, chave, dps_sem_assinatura(n))
    assert status == 403 and r["erro"] == "nao_pertence"
    assert governo.envios == 0 and governo.assinantes == []
    assert servico.guarda.registros(CNPJ_TESTE)[0]["resultado"] == "recusada_aqui"


def test_nao_assina_identificador_de_outro_cnpj_mesmo_com_prestador_certo(servico, chave, governo):
    xml = dps_sem_assinatura()
    ident = etree.fromstring(xml).find(f"{{{NS}}}infDPS").get("Id")
    trocado = xml.replace(ident.encode(), (ident[:11] + OUTRO + ident[25:]).encode())
    assert envia(servico, chave, trocado)[0] == 403 and governo.envios == 0


def test_recusa_documento_ja_assinado_com_doctype_ou_fora_do_esquema(servico, chave, governo, cert):
    raiz = D.montar(nota_mei())
    A.assinar(raiz, raiz[0].get("Id"), cert)
    assert envia(servico, chave, D.xml_bytes(raiz))[0] == 400
    xml = dps_sem_assinatura()
    com_doctype = xml.replace(b"?>", b'?><!DOCTYPE x [<!ENTITY e "x">]>', 1)
    assert envia(servico, chave, com_doctype)[0] == 400
    sem_valor = xml.replace(b"<vServ>50.00</vServ>", b"")
    status, r = envia(servico, chave, sem_valor)
    assert status == 400 and r["mensagens"]
    assert envia(servico, chave, b"<DPS/>")[0] == 400
    assert envia(servico, chave, xml, ambiente="1")[0] == 400       # a nota diz teste, o pedido diz produção
    assert governo.envios == 0


def test_so_aparelho_vinculado_e_conta_ativa(servico, chave, governo):
    xml = dps_sem_assinatura()
    assert envia(servico, "", xml)[0] == 401
    assert envia(servico, "chave-inventada", xml)[0] == 401
    servico.guarda.definir_situacao(CNPJ_TESTE, G.BLOQUEADA)
    status, r = envia(servico, chave, xml)
    assert status == 403 and r["erro"] == "conta_bloqueada"
    servico.guarda.definir_situacao(CNPJ_TESTE, G.ATIVA)
    assert pede(servico, "DELETE", "/v1/aparelho", chave=chave)[0] == 200
    assert envia(servico, chave, xml)[0] == 401
    assert governo.envios == 0


def test_codigo_de_ativacao_vale_uma_vez_e_trava_depois_de_erros(servico):
    g = servico.guarda
    codigo = g.novo_codigo(CNPJ_TESTE)
    assert pede(servico, "POST", "/v1/ativar", {"cnpj": OUTRO, "codigo": codigo})[0] == 403           # conta que não existe
    status, r = pede(servico, "POST", "/v1/ativar", {"cnpj": CNPJ_TESTE, "codigo": codigo.lower(), "aparelho": "Celular"})
    assert status == 200 and r["chave"] and r["procurador"]["documento"] == "11.444.777/0001-61"
    assert pede(servico, "POST", "/v1/ativar", {"cnpj": CNPJ_TESTE, "codigo": codigo})[0] == 403      # já usado
    codigo = g.novo_codigo(CNPJ_TESTE)
    for _ in range(G.TENTATIVAS):
        assert pede(servico, "POST", "/v1/ativar", {"cnpj": CNPJ_TESTE, "codigo": "ERRADO"})[0] == 403
    assert pede(servico, "POST", "/v1/ativar", {"cnpj": CNPJ_TESTE, "codigo": codigo})[0] == 429      # travada, mesmo com o certo
    assert g.conta_da_chave(r["chave"])["cnpj"] == CNPJ_TESTE
    assert r["chave"] not in json.dumps(g.contas()) and not g._um("SELECT * FROM aparelhos WHERE resumo = ?", r["chave"])


def test_limite_diario_por_conta(servico, chave, governo):
    servico.guarda._faz("UPDATE contas SET limite_dia = 1 WHERE cnpj = ?", CNPJ_TESTE)
    assert envia(servico, chave, dps_sem_assinatura())[0] == 200
    n = nota_mei()
    n.numero = 2
    status, r = envia(servico, chave, dps_sem_assinatura(n))
    assert status == 429 and r["erro"] == "limite" and governo.envios == 1


def test_consulta_e_cancelamento_so_de_nota_do_proprio_cnpj(servico, chave, governo):
    _, r = envia(servico, chave, dps_sem_assinatura())
    nota_chave = r["chave"]
    assert pede(servico, "GET", f"/v1/nfse/{nota_chave}", chave=chave, ambiente="2")[0] == 200
    alheia = nota_chave[:9] + OUTRO + nota_chave[23:]
    assert pede(servico, "GET", f"/v1/nfse/{alheia}", chave=chave, ambiente="2")[0] == 403
    pedido = D.xml_bytes(eventos.montar_cancelamento(nota_chave, CNPJ_TESTE, "1", "Erro na emissão da nota", "2"))
    status, _ = pede(servico, "POST", f"/v1/nfse/{nota_chave}/eventos", {"ambiente": "2", "xml": S.compacta(pedido)}, chave)
    assert status == 200 and A.verificar(etree.fromstring(governo.eventos[nota_chave])) is not None
    de_outro = D.xml_bytes(eventos.montar_cancelamento(alheia, OUTRO, "1", "Erro na emissão da nota", "2"))
    assert pede(servico, "POST", f"/v1/nfse/{alheia}/eventos", {"ambiente": "2", "xml": S.compacta(de_outro)}, chave)[0] == 403
    assert pede(servico, "POST", f"/v1/nfse/{nota_chave}/eventos", {"ambiente": "2", "xml": S.compacta(de_outro)}, chave)[0] == 403
    assert list(governo.eventos) == [nota_chave]


def test_sem_validador_de_esquema_o_servico_nao_liga(servico, monkeypatch):
    monkeypatch.setattr(D, "conferir_esquema", lambda raiz, *a: [])
    with pytest.raises(RuntimeError):
        SV.Servico(servico.guarda, servico.cert)


# --- o aplicativo ligado ao serviço -------------------------------------------------------

@pytest.fixture
def aplicativo(servico):
    banco = B.Banco()
    banco.gravar_emitente(D.Emitente(documento=CNPJ_TESTE, nome="Fulano de Tal MEI", regime=D.MEI, municipio="4314902"))
    banco.gravar("servidor_procuracao", ENDERECO)
    em = E.Emissor(banco, transporte_remoto=remoto.transporte_local(servico))
    P.iniciar(emissor=em)
    yield em
    banco.fechar()


def chama(metodo, **argumentos):
    return json.loads(P.chamar(metodo, json.dumps(argumentos)))


FORM = {"sem_cliente": True, "servico": {"codigo": "060101", "descricao": "Corte de cabelo"}, "valor": "60,00"}


def test_vincula_emite_e_cancela_sem_certificado_no_aparelho(aplicativo, servico, governo):
    assert chama("procuradora")["dado"]["nome"].startswith("PROCURADORA DE TESTE")
    r = chama("definir_modo", modo="procuracao")["dado"]
    assert r["modo"] == "procuracao" and not r["configurado"] and "vínculo" in r["falta"][0]
    assert not chama("conferir", nota=FORM)["dado"]["pode_emitir"]
    ruim = chama("vincular", codigo="ERRADO")
    assert not ruim["ok"] and "não confere" in ruim["erro"]
    r = chama("vincular", codigo=servico.guarda.novo_codigo(CNPJ_TESTE))["dado"]
    assert r["configurado"] and r["vinculo"]["procurador"]["documento"] == "11.444.777/0001-61"
    guardado = aplicativo.banco.ler("vinculo")["chave"]
    assert servico.guarda.conta_da_chave(guardado) is None            # no banco fica protegida, não a chave em si
    r = chama("emitir", nota=FORM)["dado"]
    assert r["ok"] and r["situacao"] == "autorizada", r
    assert governo.assinantes == [PROCURADORA]
    assert chama("arquivo_pdf", id=r["id"])["ok"]
    assert chama("cancelar", id=r["id"], motivo="1", texto="Nota emitida com o valor errado")["dado"]["ok"]
    assert chama("testar_conexao")["ok"]
    assert chama("desvincular")["dado"]["vinculo"] is None
    assert not chama("emitir", nota=FORM)["dado"]["ok"] and governo.envios == 1


def test_sem_procuracao_a_tela_explica_como_conceder(aplicativo, servico, governo):
    chama("vincular", codigo=servico.guarda.novo_codigo(CNPJ_TESTE))
    governo.procuracoes.clear()
    r = chama("emitir", nota=FORM)["dado"]
    assert not r["ok"] and r["situacao"] == "rejeitada"
    assert "servicos.receitafederal.gov.br" in r["dicas"][0] and "PROCURADORA DE TESTE" in r["dicas"][0]
    governo.procuracoes.add((PROCURADORA, CNPJ_TESTE))
    assert chama("emitir", nota=FORM, id=r["id"])["dado"]["ok"]


def test_resposta_perdida_confere_pelo_servico_e_nao_duplica(aplicativo, servico, governo):
    chama("vincular", codigo=servico.guarda.novo_codigo(CNPJ_TESTE))
    governo.falha = "cai_depois"
    r = chama("emitir", nota=FORM)["dado"]
    assert r["situacao"] == "incerta"
    r = chama("resolver", id=r["id"])["dado"]
    assert r["ok"] and governo.envios == 1 and len(governo.notas) == 1


def test_conta_bloqueada_depois_do_vinculo(aplicativo, servico, governo):
    chama("vincular", codigo=servico.guarda.novo_codigo(CNPJ_TESTE))
    servico.guarda.definir_situacao(CNPJ_TESTE, G.BLOQUEADA)
    r = chama("emitir", nota=FORM)["dado"]
    assert not r["ok"] and "bloqueada" in r["mensagens"][0] and governo.envios == 0


def test_modo_com_certificado_continua_igual(emissor, governo):
    P.iniciar(emissor=emissor)
    assert chama("estado")["dado"]["modo"] == "certificado"
    assert not chama("definir_modo", modo="procuracao")["ok"]         # sem endereço do serviço não há como
    assert chama("emitir", nota=FORM)["dado"]["ok"] and governo.assinantes == [CNPJ_TESTE]


# --- pela rede, como em produção -----------------------------------------------------------

def test_porta_http_de_verdade(servico, chave, governo):
    servidor = porta.servir(servico, "127.0.0.1", 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        endereco = f"http://127.0.0.1:{servidor.server_address[1]}"
        assert remoto.sobre(endereco)["procurador"]["nome"].startswith("PROCURADORA")
        cliente = remoto.ClienteRemoto(endereco, chave, "2")
        emitida = cliente.emitir(dps_sem_assinatura())
        assert len(emitida.chave) == 50 and cliente.consultar_nfse(emitida.chave)
        with pytest.raises(S.Rejeicao) as recusa:
            cliente.emitir(dps_sem_assinatura())                       # mesma DPS: o governo diz que já foi usada
        assert recusa.value.mensagens[0].codigo == "E0014"
        with pytest.raises(remoto.VinculoErro):
            remoto.ClienteRemoto(endereco, "outra", "2").emitir(dps_sem_assinatura())
        grande = urllib.request.Request(endereco + "/v1/nfse", data=b"x" * (porta.CORPO_MAXIMO + 1), method="POST")
        # O serviço responde 413 sem ler o corpo e fecha; conforme o momento, quem envia
        # recebe o 413 ou a conexão cortada. Nos dois casos nada foi processado.
        with pytest.raises((urllib.error.HTTPError, urllib.error.URLError, ConnectionError)) as erro:
            urllib.request.urlopen(grande, timeout=10)
        assert getattr(erro.value, "code", 413) == 413 and governo.envios == 2   # os dois envios de cima, nenhum a mais
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_endereco_sem_https_e_recusado():
    with pytest.raises(S.SefinErro):
        remoto.confere_endereco("http://servico.exemplo")
    assert remoto.confere_endereco("https://servico.exemplo/") == "https://servico.exemplo"
