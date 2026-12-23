"""Tabelas oficiais usadas na nota: municípios, serviços, NBS e a correlação com
a atividade do Simples Nacional e os códigos da reforma tributária.

Os JSON em notadireta/dados são gerados por ferramentas/gerar_dados.py a partir
das planilhas publicadas no Portal da NFS-e.
"""
from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from pathlib import Path

DADOS = Path(__file__).resolve().parent / "dados"


def _le(nome: str):
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


# --- Municípios --------------------------------------------------------------

@lru_cache(maxsize=1)
def municipios() -> list[tuple[str, str, str]]:
    """Lista de (código IBGE de 7 dígitos, nome, UF)."""
    return [tuple(m) for m in _le("municipios.json")]


@lru_cache(maxsize=1)
def _mun_por_codigo() -> dict[str, tuple[str, str, str]]:
    return {m[0]: m for m in municipios()}


def municipio(codigo: str) -> tuple[str, str, str] | None:
    return _mun_por_codigo().get(codigo or "")


def nome_municipio(codigo: str) -> str:
    m = municipio(codigo)
    return f"{m[1]} - {m[2]}" if m else ""


def buscar_municipios(texto: str, limite: int = 30) -> list[tuple[str, str, str]]:
    """Procura por nome (sem acento) ou 'nome uf'. Começo do nome vem primeiro."""
    alvo = sem_acento(texto).replace("-", " ").replace("/", " ").split()
    if not alvo:
        return []
    uf = alvo[-1].upper() if len(alvo) > 1 and len(alvo[-1]) == 2 else None
    ufs = {m[2] for m in municipios()}
    if uf in ufs:
        alvo = alvo[:-1]
    else:
        uf = None
    nome = " ".join(alvo)
    comeca, contem = [], []
    for m in municipios():
        if uf and m[2] != uf:
            continue
        n = sem_acento(m[1]).replace("-", " ")
        if n.startswith(nome):
            comeca.append(m)
        elif nome in n:
            contem.append(m)
    return (sorted(comeca, key=lambda m: (len(m[1]), m[1])) + contem)[:limite]


def municipio_por_nome(nome: str, uf: str) -> tuple[str, str, str] | None:
    alvo = sem_acento(nome).replace("-", " ").strip()
    for m in municipios():
        if m[2] == (uf or "").upper() and sem_acento(m[1]).replace("-", " ") == alvo:
            return m
    return None


@lru_cache(maxsize=1)
def paises() -> list[tuple[str, str]]:
    return [tuple(p) for p in _le("paises.json")]


# --- Serviços (lista nacional, cTribNac) --------------------------------------

@lru_cache(maxsize=1)
def servicos() -> list[tuple[str, str]]:
    """Lista de (código de tributação nacional de 6 dígitos, descrição)."""
    return [tuple(s) for s in _le("servicos.json")]


@lru_cache(maxsize=1)
def _serv_por_codigo() -> dict[str, tuple[str, str]]:
    return {s[0]: s for s in servicos()}


def servico(codigo: str) -> tuple[str, str] | None:
    return _serv_por_codigo().get(codigo or "")


def formata_servico(codigo: str) -> str:
    """'010101' -> '01.01.01' (item.subitem.desdobro)."""
    c = codigo or ""
    return f"{c[:2]}.{c[2:4]}.{c[4:]}" if len(c) == 6 else c


def item_lc116(codigo: str) -> str:
    """'010101' -> '01.01', chave da tabela de correlação."""
    c = codigo or ""
    return f"{c[:2]}.{c[2:4]}" if len(c) == 6 else ""


# Palavras do dia a dia -> termo usado na lista oficial. É só ajuda de busca
# (escolha deste programa, não tabela do governo): quem decide é o usuário, na lista.
SINONIMOS = {
    "aula": "ensino", "aulas": "ensino", "professor": "ensino", "professora": "ensino", "curso": "ensino",
    "reforco": "ensino", "treinamento": "treinamento", "personal": "ginastica", "academia": "ginastica",
    "encanador": "hidraulic", "eletricista": "eletric", "pedreiro": "construcao", "reforma": "reparacao",
    "obra": "construcao", "pintor": "pintura", "faxina": "limpeza", "diarista": "limpeza",
    "jardineiro": "jardinagem", "jardim": "jardinagem", "motoboy": "coleta", "entrega": "coleta",
    "site": "paginas eletronicas", "sites": "paginas eletronicas", "app": "programas de computador",
    "aplicativo": "programas de computador", "software": "programas de computador", "ti": "informatica",
    "design": "desenho", "designer": "desenho", "fotografo": "fotograf", "foto": "fotograf", "video": "cinematograf",
    "mecanico": "manutencao", "conserto": "conserto", "costura": "alfaiataria", "costureira": "alfaiataria",
    "advogado": "advocacia", "contador": "contabilidade", "medico": "medicina", "dentista": "odontologia",
    "psicologo": "psicolog", "psicologa": "psicolog", "fisioterapeuta": "fisioterapia", "nutricionista": "nutric",
    "veterinario": "veterinari", "pet": "animais", "banho": "animais", "taxi": "transporte", "frete": "transporte",
    "mudanca": "transporte", "estetica": "estetic", "maquiagem": "estetic", "massagem": "massag",
    "barbeiro": "barbearia", "manicure": "manicur", "festa": "festas", "buffet": "bufe", "dj": "musica",
    "marketing": "propaganda", "social": "propaganda", "trafego": "propaganda", "corretor": "corretagem",
    "imobiliaria": "corretagem", "seguranca": "vigilancia", "vigia": "vigilancia", "traducao": "traduc",
    "consultor": "consultoria", "engenheiro": "engenharia", "arquiteto": "arquitetura", "projeto": "projetos",
}


@lru_cache(maxsize=1)
def _texto_de_busca() -> dict[str, tuple[str, str]]:
    """Por serviço: (descrição oficial, descrição + nomes das NBS ligadas a ele), sem acento.
    As NBS trazem palavras do dia a dia que a lista de serviços não usa."""
    saida = {}
    for cod, desc in servicos():
        extra = " ".join(n[1] for n in (_correlacao().get(item_lc116(cod)) or {}).get("nbs", []))
        saida[cod] = (sem_acento(desc), sem_acento(desc + " " + extra))
    return saida


def buscar_servicos(texto: str, limite: int = 40) -> list[tuple[str, str]]:
    """Procura por código (com ou sem pontos) ou por palavras.

    Primeiro os serviços cuja descrição oficial tem as palavras; depois os que
    batem pela raiz da palavra ("cabelo" acha "cabeleireiros") ou pelas
    descrições da NBS ligada ao serviço.
    """
    t = (texto or "").strip()
    if not t:
        return []
    digitos = "".join(c for c in t if c.isdigit())
    if digitos and all(c.isdigit() or c in ". " for c in t):
        return [s for s in servicos() if s[0].startswith(digitos)][:limite]
    palavras = sem_acento(t).split()
    trocadas = " ".join(SINONIMOS.get(p, p) for p in palavras).split()
    raizes = [p[:-1] if len(p) >= 5 else p for p in trocadas]
    exatos, proximos = [], []
    busca = _texto_de_busca()
    for s in servicos():
        oficial, amplo = busca[s[0]]
        if all(p in oficial for p in palavras):
            exatos.append(s)
        elif all(r in amplo for r in raizes):
            proximos.append(s)
    return (exatos + proximos)[:limite]


# --- NBS e correlação ----------------------------------------------------------

@lru_cache(maxsize=1)
def nbs() -> dict[str, str]:
    return {n[0]: n[1] for n in _le("nbs.json")}


def formata_nbs(codigo: str) -> str:
    """'115021000' -> '1.1502.10.00'."""
    c = codigo or ""
    return f"{c[0]}.{c[1:5]}.{c[5:7]}.{c[7:]}" if len(c) == 9 else c


@lru_cache(maxsize=1)
def _correlacao() -> dict[str, dict]:
    return _le("correlacao.json")


def correlacao(codigo_servico: str) -> dict | None:
    """Dados do Anexo VIII para o item da LC 116 do serviço: NBS possíveis,
    atividades do Simples, cIndOp e classificações tributárias."""
    return _correlacao().get(item_lc116(codigo_servico))


def nbs_do_servico(codigo_servico: str) -> list[tuple[str, str]]:
    c = correlacao(codigo_servico)
    return [tuple(n) for n in c["nbs"]] if c else []


def atividades_sn(codigo_servico: str) -> list[tuple[str, str]]:
    """Códigos de atividade do Simples Nacional possíveis para o serviço
    (ex.: [('9', 'Sujeitos ao Fator R - Anexo III ou V')]); 'IMP' = atividade impeditiva."""
    c = correlacao(codigo_servico)
    return [tuple(a) for a in c["ativ_sn"]] if c else []


def indops_do_servico(codigo_servico: str) -> list[str]:
    c = correlacao(codigo_servico)
    return list(c["indop"]) if c else []


def classificacoes_do_servico(codigo_servico: str) -> list[tuple[str, str]]:
    c = correlacao(codigo_servico)
    return [tuple(x) for x in c["cclass"]] if c else []


@lru_cache(maxsize=1)
def _incidencia() -> dict[str, dict]:
    return _le("incidencia.json")


def incidencia_iss(codigo_servico: str) -> str:
    """'EP' (município do prestador), 'LP' (local da prestação) ou 'ET' (tomador)."""
    return _incidencia().get(codigo_servico or "", {}).get("li", "EP")


def grupo_exigido(codigo_servico: str) -> str:
    """'obra', 'atvEvento' ou '': bloco de detalhe que o serviço exige na DPS."""
    return _incidencia().get(codigo_servico or "", {}).get("grupo", "")


@lru_cache(maxsize=1)
def indops() -> dict[str, dict]:
    return {i["cod"]: i for i in _le("indop.json")}
