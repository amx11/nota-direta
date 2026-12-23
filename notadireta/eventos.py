"""Pedido de registro de evento da NFS-e: cancelamento (evento 101101).

Fonte: ANEXO II (SEFIN/ADN - Pedido de Registro de Evento) v1.02 e os esquemas
pedRegEvento_v1.02.xsd / tiposEventos_v1.02.xsd.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import marca, xmlu
from .documentos import limpa_documento, tipo_documento
from .dps import NS, _esquema, agora_para_emissao, formata_data_hora, xml_bytes

XSD_PEDIDO = Path(__file__).resolve().parent / "dados" / "xsd" / "pedRegEvento_v1.02.xsd"
VERSAO = "1.02"
COD_CANCELAMENTO = "101101"

MOTIVOS_CANCELAMENTO = {
    "1": "Erro na emissão",
    "2": "Serviço não prestado",
    "9": "Outros",
}

_CHAVE = re.compile(r"[0-9]{9}[0-9A-Z]{14}[0-9]{22}[0-9A-Z]{4}[0-9]")


def chave_valida(chave: str) -> bool:
    return bool(_CHAVE.fullmatch(chave or ""))


def id_pedido(chave: str, codigo_evento: str) -> str:
    """'PRE' + chave de acesso (50) + código do evento (6)."""
    return f"PRE{chave}{codigo_evento}"


def conferir_cancelamento(chave: str, autor: str, motivo: str, texto: str) -> list[str]:
    falhas = []
    if not chave_valida(chave):
        falhas.append("A chave de acesso da nota tem 50 posições.")
    if not tipo_documento(autor):
        falhas.append("O CNPJ ou CPF de quem pede o cancelamento é inválido.")
    if motivo not in MOTIVOS_CANCELAMENTO:
        falhas.append("Escolha o motivo do cancelamento.")
    t = " ".join((texto or "").split())
    if len(t) < 15:
        falhas.append("Explique o motivo com pelo menos 15 caracteres.")
    elif len(t) > 255:
        falhas.append("A explicação passa de 255 caracteres.")
    return falhas


def montar_cancelamento(
    chave: str, autor: str, motivo: str, texto: str, ambiente: str,
    momento: dt.datetime | None = None,
):
    """Monta o pedido de cancelamento (sem assinatura). Assinar o grupo infPedReg."""
    raiz = xmlu.E(NS, "pedRegEvento", versao=VERSAO)
    inf = xmlu.sub(raiz, NS, "infPedReg", Id=id_pedido(chave, COD_CANCELAMENTO))

    def el(pai, nome, valor=None):
        return xmlu.sub(pai, NS, nome, valor)

    el(inf, "tpAmb", ambiente)
    el(inf, "verAplic", marca.VER_APLIC)
    el(inf, "dhEvento", formata_data_hora(momento or agora_para_emissao()))
    el(inf, "CPFAutor" if tipo_documento(autor) == "CPF" else "CNPJAutor", limpa_documento(autor))
    el(inf, "chNFSe", chave)
    ev = el(inf, "e101101")
    el(ev, "xDesc", "Cancelamento de NFS-e")
    el(ev, "cMotivo", motivo)
    el(ev, "xMotivo", " ".join((texto or "").split())[:255])
    return raiz


def conferir_esquema(raiz) -> list[str]:
    confere = _esquema(str(XSD_PEDIDO))
    return confere(xml_bytes(raiz)) if confere else []
