"""Assinatura digital XML (XMLDSIG envelopada) dos documentos da NFS-e.

A DPS é assinada no grupo infDPS e o pedido de evento no grupo infPedReg;
o elemento Signature entra como último filho da raiz, sem prefixo de
namespace (a recepção rejeita prefixos: regra E1228).

Os manuais remetem à norma XMLDSIG sem fixar algoritmos. Dois conjuntos são
vistos em notas aceitas em produção:
  - "sha256": canonicalização exclusiva + RSA-SHA256 + resumo SHA-256;
  - "sha1":   canonicalização 1.0 + RSA-SHA1 + resumo SHA-1 (legado).
A conferência (verificar) aceita os dois, com ou sem comentários.

A forma canônica vem de xmlu.canonico (Python puro). Nos documentos da NFS-e,
que só usam namespace padrão, as canonicalizações 1.0 e exclusiva produzem os
mesmos bytes; os testes comparam com a lxml e com uma NFS-e real.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from . import xmlu
from .certificado import Certificado

DSIG = "http://www.w3.org/2000/09/xmldsig#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
C14N_COM = C14N + "#WithComments"
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
EXC_C14N_COM = EXC_C14N + "WithComments"
ENVELOPADA = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"

PERFIS = {
    "sha256": (EXC_C14N, RSA_SHA256, SHA256),
    "sha1": (C14N, RSA_SHA1, SHA1),
}

_CANONICALIZACOES = {C14N, C14N_COM, EXC_C14N, EXC_C14N_COM}
_RESUMO = {SHA1: hashlib.sha1, SHA256: hashlib.sha256}
_HASH_ASSIN = {RSA_SHA1: hashes.SHA1, RSA_SHA256: hashes.SHA256}


class AssinaturaErro(Exception):
    pass


def _q(nome: str) -> str:
    return f"{{{DSIG}}}{nome}"


def _acha_por_id(raiz, ident: str):
    alvo = xmlu.acha_por_id(raiz, ident)
    if alvo is None:
        raise AssinaturaErro(f"Elemento com Id '{ident}' não encontrado para assinar.")
    return alvo


def _tem_comentario(elemento) -> bool:
    return any(not isinstance(e.tag, str) for e in elemento.iter())


def assinar(raiz, ident: str, cert: Certificado, perfil: str = "sha256"):
    """Assina o elemento de Id `ident` e anexa Signature como último filho de `raiz`.

    Devolve o elemento Signature criado.
    """
    try:
        canon, metodo, resumo = PERFIS[perfil]
    except KeyError:
        raise AssinaturaErro(f"Perfil de assinatura desconhecido: {perfil}") from None
    for antigo in raiz.findall(_q("Signature")):
        raiz.remove(antigo)
    alvo = _acha_por_id(raiz, ident)
    valor_resumo = base64.b64encode(_RESUMO[resumo](xmlu.canonico(alvo)).digest()).decode("ascii")

    ass = xmlu.sub(raiz, DSIG, "Signature")
    info = xmlu.sub(ass, DSIG, "SignedInfo")
    xmlu.sub(info, DSIG, "CanonicalizationMethod", Algorithm=canon)
    xmlu.sub(info, DSIG, "SignatureMethod", Algorithm=metodo)
    ref = xmlu.sub(info, DSIG, "Reference", URI=f"#{ident}")
    trans = xmlu.sub(ref, DSIG, "Transforms")
    xmlu.sub(trans, DSIG, "Transform", Algorithm=ENVELOPADA)
    xmlu.sub(trans, DSIG, "Transform", Algorithm=canon)
    xmlu.sub(ref, DSIG, "DigestMethod", Algorithm=resumo)
    xmlu.sub(ref, DSIG, "DigestValue", valor_resumo)

    assinatura = cert.chave.sign(xmlu.canonico(info), padding.PKCS1v15(), _HASH_ASSIN[metodo]())
    xmlu.sub(ass, DSIG, "SignatureValue", base64.b64encode(assinatura).decode("ascii"))
    chave_info = xmlu.sub(ass, DSIG, "KeyInfo")
    dados = xmlu.sub(chave_info, DSIG, "X509Data")
    xmlu.sub(dados, DSIG, "X509Certificate", cert.cert_base64())
    return ass


def verificar(raiz, assinatura=None) -> x509.Certificate:
    """Confere resumo e assinatura. Devolve o certificado que assinou.

    `assinatura` escolhe qual Signature conferir; sem ela, a que é filha direta de `raiz`.
    Lança AssinaturaErro quando não confere.
    """
    ass = assinatura if assinatura is not None else raiz.find(_q("Signature"))
    if ass is None:
        raise AssinaturaErro("Documento sem assinatura.")
    info = ass.find(_q("SignedInfo"))
    ref = info.find(_q("Reference"))
    canon_info = info.find(_q("CanonicalizationMethod")).get("Algorithm")
    metodo = info.find(_q("SignatureMethod")).get("Algorithm")
    resumo = ref.find(_q("DigestMethod")).get("Algorithm")
    if metodo not in _HASH_ASSIN or resumo not in _RESUMO:
        raise AssinaturaErro(f"Algoritmo não suportado na conferência: {metodo} / {resumo}")
    canons = [canon_info] + [t.get("Algorithm") for t in ref.iter(_q("Transform")) if t.get("Algorithm") != ENVELOPADA]
    if any(c not in _CANONICALIZACOES for c in canons):
        raise AssinaturaErro(f"Canonicalização não suportada: {canons}")
    ident = (ref.get("URI") or "").lstrip("#")
    alvo = _acha_por_id(raiz, ident)
    if _tem_comentario(alvo) and any(c.endswith("WithComments") for c in canons):
        raise AssinaturaErro("Documento com comentários assinados: conferência não suportada.")

    # Transformação "envelopada": a assinatura não entra no próprio resumo.
    calculado = _RESUMO[resumo](xmlu.canonico(alvo, pular=ass)).digest()
    informado = base64.b64decode(ref.find(_q("DigestValue")).text or "")
    if calculado != informado:
        raise AssinaturaErro("O conteúdo foi alterado depois de assinado (resumo não confere).")

    cert_b64 = ass.find(f"{_q('KeyInfo')}/{_q('X509Data')}/{_q('X509Certificate')}")
    if cert_b64 is None or not (cert_b64.text or "").strip():
        raise AssinaturaErro("Assinatura sem o certificado de quem assinou.")
    cert = x509.load_der_x509_certificate(base64.b64decode(cert_b64.text))
    valor = base64.b64decode(ass.find(_q("SignatureValue")).text or "")
    try:
        cert.public_key().verify(valor, xmlu.canonico(info), padding.PKCS1v15(), _HASH_ASSIN[metodo]())
    except InvalidSignature:
        raise AssinaturaErro("A assinatura não confere com o certificado informado.") from None
    return cert
