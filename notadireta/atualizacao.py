"""Canal de atualização: o aplicativo pergunta ao site qual é a versão mais recente.

O site publica um arquivo pequeno, `versao.json`:

    {"versao": "0.3.4",
     "apk": "https://github.com/amx11/nota-direta/releases/download/v0.3.4/Nota-Direta-0.3.4.apk",
     "notas": ["O que mudou, em frases curtas"]}

Ao abrir, o aplicativo lê esse arquivo e, havendo versão mais nova que a instalada, mostra o
aviso com o botão que baixa o APK pelo navegador do aparelho. Duas travas não dependem daqui:
a instalação é sempre confirmada pela pessoa (o Android exige), e só entra por cima um APK com
a mesma assinatura do que já está instalado. O que este módulo garante é que o endereço de
download seja nosso e que um arquivo malformado ou fora do ar nunca atrapalhe o uso.
"""
from __future__ import annotations

import re

from . import consultas, marca

# Só destes lugares o aplicativo aceita baixar uma versão nova.
ORIGENS_DO_APK = (
    "https://nfdireta.com/",
    "https://github.com/amx11/nota-direta/releases/download/",
)
_VERSAO = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
SEM_NOVIDADE = {"tem": False, "versao": "", "apk": "", "notas": []}


def partes(versao: str) -> tuple[int, int, int]:
    """'0.3.4' -> (0, 3, 4). Lança ValueError se não for uma versão."""
    if not isinstance(versao, str) or not _VERSAO.fullmatch(versao):
        raise ValueError(f"versão inválida: {versao!r}")
    a, b, c = (int(p) for p in versao.split("."))
    return a, b, c


def ler(dado) -> dict | None:
    """Confere o conteúdo do versao.json. Devolve só os campos usados, ou None se não servir."""
    if not isinstance(dado, dict):
        return None
    versao, apk, notas = dado.get("versao"), dado.get("apk"), dado.get("notas") or []
    try:
        partes(versao)
    except ValueError:
        return None
    if not isinstance(apk, str) or not apk.startswith(ORIGENS_DO_APK) or not apk.endswith(".apk") or len(apk) > 300:
        return None
    if any(c.isspace() or c in "\"'<>\\" for c in apk):
        return None
    if not isinstance(notas, list):
        notas = []
    notas = [" ".join(n.split())[:200] for n in notas if isinstance(n, str) and n.strip()][:6]
    return {"versao": versao, "apk": apk, "notas": notas}


def situacao(atual: str, publicada: dict | None) -> dict:
    """O que a tela mostra: há versão mais nova que a instalada?"""
    if not publicada or partes(publicada["versao"]) <= partes(atual):
        return dict(SEM_NOVIDADE)
    return {"tem": True, **publicada}


def consultar() -> dict:
    """Pergunta ao site e compara com a versão instalada. Nunca lança: sem internet, sem resposta
    ou com arquivo estranho, a resposta é "sem novidade" e o aplicativo segue como está."""
    try:
        return situacao(marca.VERSAO, ler(consultas._json(marca.ENDERECO_VERSAO)))
    except Exception:  # noqa: BLE001 — conferir atualização nunca pode impedir o uso
        return dict(SEM_NOVIDADE)
