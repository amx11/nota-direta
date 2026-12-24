"""Canal de atualização: o aplicativo só avisa de versão mais nova, só aceita baixar dos nossos
endereços, e nenhum arquivo estranho ou falta de internet atrapalha o uso."""
from __future__ import annotations

import json

import pytest

from notadireta import atualizacao as A, banco as B, consultas, emissao as E, marca, ponte as P

APK = "https://github.com/amx11/nota-direta/releases/download/v9.9.9/Nota-Direta-9.9.9.apk"


def publicado(**troca) -> dict:
    return {"versao": "9.9.9", "apk": APK, "notas": ["Máscara de CNPJ", "Sugestão de clientes"], **troca}


def test_compara_versoes_como_numeros_e_nao_como_texto():
    assert A.partes("0.3.10") > A.partes("0.3.9") > A.partes("0.3.3")
    assert A.partes("1.0.0") > A.partes("0.99.99")
    for ruim in ("0.3", "0.3.4.1", "v0.3.4", "0.3.x", "", None, 34):
        with pytest.raises(ValueError):
            A.partes(ruim)


def test_avisa_so_de_versao_mais_nova():
    assert A.situacao("0.3.3", A.ler(publicado(versao="0.3.4"))) == {"tem": True, "versao": "0.3.4", "apk": APK, "notas": ["Máscara de CNPJ", "Sugestão de clientes"]}
    assert A.situacao("0.3.4", A.ler(publicado(versao="0.3.4")))["tem"] is False      # a mesma versão
    assert A.situacao("0.3.5", A.ler(publicado(versao="0.3.4")))["tem"] is False      # o site ainda mostra a anterior
    assert A.situacao("0.3.3", None) == A.SEM_NOVIDADE


@pytest.mark.parametrize("apk", [
    "https://sitio-de-outro.exemplo/Nota-Direta-9.9.9.apk",                              # outro site
    "http://nfdireta.com/Nota-Direta-9.9.9.apk",                                         # sem https
    "https://nfdireta.com.exemplo/Nota-Direta-9.9.9.apk",                                # domínio parecido
    "https://github.com/outra-conta/nota-direta/releases/download/v9/Nota-Direta.apk",   # outra conta do GitHub
    "https://nfdireta.com/arquivo.exe",                                                  # não é APK
    "https://nfdireta.com/a b.apk", "https://nfdireta.com/a\".apk", "", None, 7, ["https://nfdireta.com/a.apk"],
])
def test_so_aceita_baixar_dos_nossos_enderecos(apk):
    assert A.ler(publicado(apk=apk)) is None


def test_aceita_o_apk_no_proprio_site():
    assert A.ler(publicado(apk="https://nfdireta.com/baixar/Nota-Direta-9.9.9.apk"))["apk"].startswith("https://nfdireta.com/")


@pytest.mark.parametrize("dado", [None, [], "texto", {}, {"versao": "9.9.9"}, {"apk": APK}, publicado(versao="nova"), publicado(versao=9)])
def test_arquivo_malformado_vira_sem_novidade(dado):
    assert A.ler(dado) is None


def test_as_notas_sao_limpas_e_limitadas():
    lido = A.ler(publicado(notas=["  linha\ncom   quebra  ", 5, "", "x" * 500] + ["mais"] * 20))
    assert lido["notas"][0] == "linha com quebra" and len(lido["notas"][1]) == 200 and len(lido["notas"]) == 6
    assert A.ler(publicado(notas="não é lista"))["notas"] == []


def test_consulta_o_endereco_do_site_e_nunca_lanca(monkeypatch):
    pedidos = []

    def responde(url):
        pedidos.append(url)
        return publicado()

    monkeypatch.setattr(consultas, "_json", responde)
    assert A.consultar()["tem"] is True and pedidos == [marca.ENDERECO_VERSAO] == ["https://nfdireta.com/versao.json"]
    monkeypatch.setattr(consultas, "_json", lambda url: None)                    # sem internet ou site fora do ar
    assert A.consultar() == A.SEM_NOVIDADE
    monkeypatch.setattr(consultas, "_json", lambda url: (_ for _ in ()).throw(RuntimeError("falha qualquer")))
    assert A.consultar() == A.SEM_NOVIDADE
    monkeypatch.setattr(consultas, "_json", lambda url: publicado(versao=marca.VERSAO))
    assert A.consultar()["tem"] is False


def test_a_tela_pergunta_pela_ponte(monkeypatch):
    P.iniciar(emissor=E.Emissor(B.Banco()))
    monkeypatch.setattr(consultas, "_json", lambda url: publicado())
    r = json.loads(P.chamar("atualizacao"))
    assert r["ok"] and r["dado"]["tem"] is True and r["dado"]["versao"] == "9.9.9" and r["dado"]["apk"] == APK


def test_a_demonstracao_do_navegador_nao_oferece_apk(monkeypatch):
    P.iniciar(emissor=E.Emissor(B.Banco()), demonstracao=True)
    monkeypatch.setattr(consultas, "_json", lambda url: publicado())
    assert json.loads(P.chamar("atualizacao"))["dado"]["tem"] is False
