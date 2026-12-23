"""Gera as tabelas do programa a partir das planilhas oficiais em docs/oficial.

Uso: python ferramentas/gerar_dados.py

Fontes (Portal da NFS-e, gov.br/nfse, Biblioteca > Documentação técnica):
  Anexo A  - municípios do IBGE e países ISO2
  Anexo B  - lista de serviços nacional (cTribNac) e NBS 2.0
  Anexo VII - códigos indicadores de operação (cIndOp)
  Anexo VIII - correlação item da LC 116 x NBS x atividade do Simples x cIndOp x cClassTrib
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import openpyxl

RAIZ = Path(__file__).resolve().parent.parent
OFICIAL = RAIZ / "docs" / "oficial"
SAIDA = RAIZ / "notadireta" / "dados"

FONTES = {
    "anexo_a": "anexo-a-municipio-ibge-paises-iso2-snnfse-v1.00-20251210.xlsx",
    "anexo_b": "anexo-b-nbs2-lista-servico-nacional-snnfse-v1.01-20260122.xlsx",
    "anexo_i": "anexo-i-sefin-adn-dps-nfse-snnfse-v1-02-20261210.xlsx",
    "anexo_vii": "anexovii-indop_ibscbs_v1-03-00-nt009.xlsx",
    "anexo_viii": "anexo_viii-tabela-correlacao-v01-02-00-20261026.xlsx",
}


UF_IBGE = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}


def _linhas(arquivo: str, aba: str):
    wb = openpyxl.load_workbook(OFICIAL / arquivo, read_only=True, data_only=True)
    ws = wb[aba]
    for linha in ws.iter_rows(values_only=True):
        yield ["" if c is None else str(c).strip() for c in linha]


def _so_digitos(s: str) -> str:
    return re.sub(r"\D", "", s)


def _grava(nome: str, dado) -> None:
    caminho = SAIDA / nome
    caminho.write_text(json.dumps(dado, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{nome}: {len(dado)} registros, {caminho.stat().st_size} bytes")


def municipios():
    saida = []
    for i, l in enumerate(_linhas(FONTES["anexo_a"], "TAB.MUN_IBGE")):
        if i == 0 or not l[3]:
            continue
        cod = _so_digitos(l[3])
        if len(cod) != 7:
            raise SystemExit(f"código de município inesperado: {l}")
        # A planilha traz a sigla em branco em parte das linhas: a UF sai do
        # próprio código do IBGE (dois primeiros dígitos).
        uf = UF_IBGE.get(cod[:2])
        if not uf or (l[1] and l[1] != uf):
            raise SystemExit(f"UF inesperada: {l}")
        saida.append([cod, l[2], uf])
    _grava("municipios.json", saida)


def paises():
    saida = []
    for i, l in enumerate(_linhas(FONTES["anexo_a"], "TAB.PAÍS_ISO2")):
        if i == 0 or not l[0]:
            continue
        saida.append([l[0], l[1]])
    _grava("paises.json", saida)


def servicos():
    """Lista de serviços nacional: só as linhas com código de tributação (6 dígitos)."""
    saida = []
    for i, l in enumerate(_linhas(FONTES["anexo_b"], "LISTA.SERV.NAC.")):
        if i == 0 or not l[0]:
            continue
        cod = _so_digitos(l[0]).zfill(6)
        if len(cod) != 6:
            raise SystemExit(f"código de serviço inesperado: {l}")
        saida.append([cod, l[4]])
    _grava("servicos.json", saida)


def nbs():
    """NBS 2.0: só os códigos completos (9 dígitos), que são os aceitos na DPS."""
    saida = []
    for i, l in enumerate(_linhas(FONTES["anexo_b"], "LISTA.NBS_v2.0")):
        if i == 0 or not l[0]:
            continue
        cod = _so_digitos(l[0])
        if len(cod) == 9:
            saida.append([cod, l[1]])
    _grava("nbs.json", saida)


def indop():
    saida = []
    for i, l in enumerate(_linhas(FONTES["anexo_vii"], "cIndOp Public")):
        if i == 0 or not re.fullmatch(r"\d{6}", l[0]):
            continue
        l = l + [""] * 10
        saida.append({
            "cod": l[0], "tipo": l[1], "caracteristica": l[2], "local": l[3],
            "lei": l[4], "nfse": l[7].upper() == "S", "incidencia": l[9],
        })
    _grava("indop.json", saida)


def correlacao():
    """Por item da LC 116 (ex.: '01.01'): NBS possíveis, atividade do Simples,
    cIndOp e classificações tributárias. A planilha é esparsa: a 1ª linha do item
    traz tudo e as seguintes só o que muda."""
    itens: dict[str, dict] = {}
    atual = None
    for i, l in enumerate(_linhas(FONTES["anexo_viii"], "tabela geral")):
        if i == 0:
            continue
        l = l + [""] * 10
        if re.fullmatch(r"\d{2}\.\d{2}", l[0]):
            atual = itens.setdefault(l[0], {
                "descricao": l[1], "nbs": [], "ativ_sn": [], "indop": [], "incidencia": [], "cclass": [],
            })
        if atual is None:
            continue
        if l[2]:
            cod = _so_digitos(l[2])
            if len(cod) == 9 and cod not in [n[0] for n in atual["nbs"]]:
                atual["nbs"].append([cod, l[3]])
        if l[4] and l[4] not in [a[0] for a in atual["ativ_sn"]]:
            atual["ativ_sn"].append([l[4], l[5]])
        if re.fullmatch(r"\d{6}", l[6]) and l[6] not in atual["indop"]:
            atual["indop"].append(l[6])
        if l[7] and l[7] not in atual["incidencia"]:
            atual["incidencia"].append(l[7])
        if re.fullmatch(r"\d{6}", l[8]) and l[8] not in [c[0] for c in atual["cclass"]]:
            atual["cclass"].append([l[8], l[9]])
    _grava("correlacao.json", itens)


def incidencia():
    """Local de incidência do ISSQN por serviço (Anexo I, aba MUN.INCID_INFO.SERV_ISSQN):
    EP = estabelecimento do prestador, LP = local da prestação, ET = estabelecimento do tomador.
    'grupo' diz qual bloco de detalhe o serviço exige na DPS: 'obra', 'atvEvento' ou ''."""
    saida = {}
    for l in _linhas(FONTES["anexo_i"], "MUN.INCID_INFO.SERV_ISSQN"):
        l = l + [""] * 8
        cod = _so_digitos(l[0])
        if not cod or not l[0].strip().isdigit():
            continue
        cod = cod.zfill(6)
        if "X" in l[3].upper():
            li = "LP"
        elif l[4] not in ("-", ""):
            li = "ET"
        else:
            li = "EP"
        saida[cod] = {"li": li, "grupo": l[6] if l[6] in ("obra", "atvEvento") else ""}
    _grava("incidencia.json", saida)


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    incidencia()
    municipios()
    paises()
    servicos()
    nbs()
    indop()
    correlacao()
    (SAIDA / "FONTES.json").write_text(json.dumps(FONTES, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
