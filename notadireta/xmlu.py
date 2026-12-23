"""XML em Python puro: montar, ler e escrever na forma canônica.

Existe para o programa não depender de biblioteca nativa de XML: no Android,
a libxml2 disponível não carrega em aparelhos com página de memória de 16 KB.

A escrita já sai na forma canônica (Canonical XML / Exclusive C14N, sem
comentários). Vale para os documentos da NFS-e, que usam só namespace padrão
(sem prefixos, que o governo rejeita: regra E1228), sem atributos com
namespace e sem instruções de processamento. Nesses documentos a
canonicalização 1.0 e a exclusiva dão os mesmos bytes; os testes conferem
este módulo contra a lxml e contra uma NFS-e real assinada.

As funções aceitam elementos do xml.etree e também da lxml (mesma interface).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

DECLARACAO = b'<?xml version="1.0" encoding="UTF-8"?>'


class XmlErro(ValueError):
    pass


def E(ns: str, nome: str, texto: str | None = None, **atributos) -> ET.Element:
    """Elemento novo no namespace `ns`."""
    e = ET.Element(f"{{{ns}}}{nome}", atributos)
    if texto is not None:
        e.text = texto
    return e


def sub(pai, ns: str, nome: str, texto: str | None = None, **atributos) -> ET.Element:
    """Filho novo de `pai`, no namespace `ns`."""
    e = ET.SubElement(pai, f"{{{ns}}}{nome}", atributos)
    if texto is not None:
        e.text = texto
    return e


def _partes(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        ns, _, local = tag[1:].partition("}")
        return ns, local
    return "", tag


def _texto(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#xD;")


def _atributo(t: str) -> str:
    return (
        t.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
        .replace("\t", "&#x9;").replace("\n", "&#xA;").replace("\r", "&#xD;")
    )


def _escreve(e, ns_em_vigor: str | None, saida: list[str], pular) -> None:
    if e is pular:
        return
    if not isinstance(e.tag, str):
        return  # comentário ou instrução de processamento: fora da forma canônica sem comentários
    ns, local = _partes(e.tag)
    saida.append("<" + local)
    if ns != ns_em_vigor and not (ns == "" and ns_em_vigor is None):
        saida.append(f' xmlns="{_atributo(ns)}"')
    for nome in sorted(e.attrib):
        if nome.startswith("{"):
            raise XmlErro(f"Atributo com namespace não é suportado: {nome}")
        saida.append(f' {nome}="{_atributo(e.attrib[nome])}"')
    saida.append(">")
    if e.text:
        saida.append(_texto(e.text))
    for filho in e:
        _escreve(filho, ns, saida, pular)
        if filho is not pular and filho.tail:
            saida.append(_texto(filho.tail))
    saida.append(f"</{local}>")


def canonico(elemento, pular=None) -> bytes:
    """Forma canônica do elemento e de tudo dentro dele, em UTF-8.

    O namespace do elemento é declarado nele mesmo, como a canonicalização
    exige para um trecho tirado do documento. `pular` deixa um descendente de
    fora (a própria assinatura, na transformação "envelopada").
    """
    saida: list[str] = []
    _escreve(elemento, None, saida, pular)
    return "".join(saida).encode("utf-8")


def documento(raiz) -> bytes:
    """Documento completo para envio: declaração XML e a raiz em forma canônica."""
    return DECLARACAO + canonico(raiz)


def analisa(dados: bytes | str) -> ET.Element:
    """Lê um XML. Lança XmlErro quando não é XML bem formado."""
    if isinstance(dados, str):
        dados = dados.encode("utf-8")
    try:
        return ET.fromstring(dados)
    except ET.ParseError as e:
        raise XmlErro(f"O arquivo não é um XML válido: {e}") from e


def acha_por_id(raiz, ident: str):
    """Elemento com o atributo Id (ou id) igual a `ident`; None se não houver."""
    for e in raiz.iter():
        if isinstance(e.tag, str) and (e.get("Id") == ident or e.get("id") == ident):
            return e
    return None


def contem(ancestral, alvo) -> bool:
    """Diz se `alvo` está dentro de `ancestral` (ou é o próprio)."""
    return any(e is alvo for e in ancestral.iter())
