"""DANFSe: uma página, com os dados do XML e as marcas exigidas pela NT 008."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import fitz
import pytest

from notadireta import danfse
from notadireta.documentos import formata_cnpj, formata_cpf
from tests.conftest import amostra_real, dados_da_amostra, nota_simples

AMOSTRA = amostra_real()
REAL = dados_da_amostra()


def _texto(pdf: bytes) -> str:
    doc = fitz.open(stream=pdf, filetype="pdf")
    assert len(doc) == 1, "o DANFSe tem de caber em uma única página (NT 008, item 2.2)"
    return doc[0].get_text()


def test_danfse_da_nota_real():
    t = _texto(danfse.gerar(AMOSTRA.read_bytes()))
    for esperado in (
        "DANFSe v2.1", "Documento Auxiliar da NFS-e",
        REAL["chave"],
        "1467", "03/03/2026", "03/03/2026 12:17:37", "5306",
        formata_cnpj(REAL["emit_cnpj"]), REAL["emit_nome"], "São Luís / MA", "2111300 / 65045-215",
        formata_cpf(REAL["toma_doc"]), REAL["toma_nome"], "São José de Ribamar / MA",
        "25.01.01", "Pagamento de mensalidade plano", "R$ 51,60",
        "Prestador", "NFS-e Gerada", "NFS-e regular", "Não Retido", "Operação tributável",
        "Sefin Nacional NFS-e", "Produção", "Alíquota no Simples Nacional: 0,00 %",
        "O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO",
        "INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e",
    ):
        assert esperado in t, esperado
    assert "SEM VALIDADE JURÍDICA" not in t and "CANCELADA" not in t


def test_danfse_de_teste_e_cancelada(emissor):
    from notadireta import dps as D

    n = emissor.nova_nota()
    n.servico = D.Servico(codigo="060101", descricao="Corte de cabelo")
    n.valor = Decimal("80")
    r = emissor.emitir(n)
    xml = bytes(emissor.banco.nota(r.nota_id)["xml_nfse"])
    t = _texto(danfse.gerar(xml))
    assert "NFS-e SEM VALIDADE JURÍDICA" in t and "Homologação" in t
    assert "TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e" in t
    assert "DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e" in t
    assert "Optante - Microempreendedor Individual" in t
    assert "1.2602.10.00" in t and "000 / 000001" in t and "030101" in t
    assert "CANCELADA" in _texto(danfse.gerar(xml, cancelada=True))
    assert "SUBSTITUÍDA" in _texto(danfse.gerar(xml, substituida=True))
    # pelo fluxo do programa: arquivo gravado na pasta do mês
    arq = emissor.exportar_pdf(r.nota_id)
    assert arq.suffix == ".pdf" and arq.read_bytes().startswith(b"%PDF")


def test_descricao_enorme_continua_em_uma_pagina(emissor):
    from notadireta import dps as D

    n = emissor.nova_nota()
    n.servico = D.Servico(codigo="060101", descricao="Linha de serviço muito detalhada. " * 58, informacoes="Observação longa. " * 100)
    n.tomador = nota_simples().tomador
    n.valor = Decimal("80")
    r = emissor.emitir(n)
    assert r.ok, r
    t = _texto(danfse.gerar(bytes(emissor.banco.nota(r.nota_id)["xml_nfse"])))
    assert "..." in t and "VALOR LÍQUIDO DA NFS-e" in t and "INFORMAÇÕES COMPLEMENTARES" in t
    assert "Cliente de Teste S.A." in t and "Porto Alegre / RS" in t


def test_xml_que_nao_e_nota_e_recusado():
    with pytest.raises(ValueError):
        danfse.gerar(b"<DPS xmlns='http://www.sped.fazenda.gov.br/nfse'/>")
