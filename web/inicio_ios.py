"""Aplicativo de iPhone: o mesmo núcleo do Android, com o aparelho fazendo o que só ele pode.

No iPhone o programa roda dentro do aplicativo (ios/App/NotaDiretaApp.swift), que oferece ao
núcleo, por endereços do próprio programa (/__nativo/...), a conexão com o governo apresentando
o certificado digital da empresa, o cofre do aparelho e a abertura dos arquivos. Com isso o
iPhone faz o mesmo que o Android: emite com o certificado da empresa ou sem certificado, pelo
serviço de emissão.
"""
from __future__ import annotations

import base64
import json
import os
import secrets

from notadireta import banco as B, certificado, consultas, emissao, marca, ponte, sefin

_emissor: emissao.Emissor | None = None
_identidades: dict[int, tuple[str, str]] = {}


def _nativo(caminho: str, dado: dict) -> dict:
    """Pede algo ao aparelho. Pedido síncrono, permitido aqui porque o núcleo roda fora da tela."""
    from js import XMLHttpRequest

    texto = json.dumps(dado)
    pedido = XMLHttpRequest.new()
    pedido.open("POST", "/__nativo/" + caminho, False)
    pedido.setRequestHeader("Content-Type", "application/json")
    if len(texto) < 60000:  # há versões do iOS que não entregam o corpo: o mesmo conteúdo vai num cabeçalho
        pedido.setRequestHeader("X-ND-Pedido", base64.b64encode(texto.encode("utf-8")).decode("ascii"))
    pedido.send(texto)
    try:
        return json.loads(str(pedido.responseText))
    except ValueError:
        return {"erro": "aparelho", "texto": "resposta ilegível do aparelho"}


def _identidade(cert) -> tuple[str, str]:
    """O certificado no formato que o iPhone abre (PKCS#12 com a proteção antiga, a única que ele aceita em todas as versões)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.serialization import PrivateFormat, pkcs12

    serie = cert.cert.serial_number
    if serie not in _identidades:
        senha = secrets.token_hex(16)
        protecao = (PrivateFormat.PKCS12.encryption_builder().kdf_rounds(20000)
                    .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC).hmac_hash(hashes.SHA1()).build(senha.encode("ascii")))
        p12 = pkcs12.serialize_key_and_certificates(b"notadireta", cert.chave, cert.cert, list(cert.cadeia) or None, protecao)
        _identidades.clear()
        _identidades[serie] = (base64.b64encode(p12).decode("ascii"), senha)
    return _identidades[serie]


def _http(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict, cert=None) -> sefin.Resposta:
    dado = {"metodo": metodo, "url": url, "corpo": base64.b64encode(corpo).decode("ascii") if corpo else "",
            "cabecalhos": {str(k): str(v) for k, v in (cabecalhos or {}).items()}}
    if cert is not None:
        dado["p12"], dado["senha"] = _identidade(cert)
    r = _nativo("http", dado)
    if r.get("erro"):
        if r["erro"] == "tempo":
            raise sefin.SemConexao("O servidor demorou demais para responder.")
        if r["erro"] in ("tls", "certificado"):
            raise sefin.SemConexao("O servidor recusou a conexão segura. Em geral é o certificado digital: vencido, revogado "
                                   f"ou fora do padrão ICP-Brasil. ({r.get('texto') or r['erro']})")
        raise sefin.SemConexao(f"Sem conexão: {r.get('texto') or r['erro']}")
    return sefin.Resposta(int(r.get("status") or 0), base64.b64decode(r.get("corpo") or ""))


def _governo(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> sefin.Resposta:
    """Conversa com o governo: a conexão sai do aparelho levando o certificado da empresa."""
    try:
        cert = _emissor.certificado()
    except certificado.CertificadoErro as e:
        raise sefin.SefinErro("Cadastre o certificado digital antes de falar com o governo.") from e
    return _http(metodo, url, corpo, cabecalhos, cert)


def _json_pelo_aparelho(url: str) -> dict | None:
    """CEP, CNPJ e versão: consulta comum, sem certificado."""
    try:
        r = _http("GET", url, None, {"Accept": "application/json"})
        dado = json.loads(r.corpo.decode("utf-8")) if r.status == 200 else None
    except Exception:  # noqa: BLE001 — sem resposta: a tela pede para preencher à mão
        return None
    return dado if isinstance(dado, dict) else None


def _cofre(acao: str, dados: bytes) -> bytes:
    r = _nativo("cofre/" + acao, {"dados": base64.b64encode(dados).decode("ascii")})
    if r.get("erro"):
        raise certificado.CertificadoErro("O cofre do aparelho não respondeu. Reinicie o aplicativo e tente de novo.")
    return base64.b64decode(r["dados"])


def iniciar(pasta: str) -> None:
    global _emissor
    os.makedirs(pasta, exist_ok=True)
    os.environ["NOTADIRETA_DADOS"] = pasta
    certificado.usar_cofre(lambda d: _cofre("proteger", d), lambda d: _cofre("revelar", d))
    consultas._json = _json_pelo_aparelho
    marca.ENDERECO_VERSAO = ""   # no iPhone quem atualiza o aplicativo é a loja
    _emissor = emissao.Emissor(B.Banco(), transporte=_governo, transporte_remoto=lambda m, u, c, h: _http(m, u, c, h))
    ponte.iniciar(emissor=_emissor)
