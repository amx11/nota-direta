"""Versão do navegador com conta (iPhone, computador): notas de verdade, pelo serviço de emissão.

De uma página da web não há como apresentar certificado digital ao governo. Por isso aqui a
nota sai sempre pelo serviço de emissão do site (por procuração): o programa monta a nota no
navegador e a manda, sem assinatura, ao serviço, que confere, assina com o certificado da
procuradora e repassa ao governo.

Os dados (empresa, clientes, serviços, notas) ficam guardados neste navegador, numa pasta por
empresa; quem liga a pasta ao armazenamento do navegador é o trabalhador.js.
"""
from __future__ import annotations

import os

from inicio_web import _json_pelo_navegador
from notadireta import banco as B, certificado, consultas, emissao, ponte, sefin

# Cabeçalhos que o navegador não deixa a página definir (ele mesmo os preenche).
_PROIBIDOS = {"user-agent", "host", "content-length", "connection", "origin", "referer", "cookie"}


def _pelo_navegador(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> sefin.Resposta:
    """Leva um pedido ao serviço de emissão pelo próprio navegador (pedido síncrono, permitido no worker)."""
    from js import XMLHttpRequest

    pedido = XMLHttpRequest.new()
    try:
        pedido.open(metodo, url, False)
        for nome, valor in (cabecalhos or {}).items():
            if nome.lower() not in _PROIBIDOS:
                pedido.setRequestHeader(nome, valor)
        pedido.send(corpo.decode("utf-8") if corpo else None)
    except Exception as e:  # sem rede: o navegador lança em vez de devolver resposta
        raise sefin.SemConexao("Sem resposta do serviço de emissão. Confira a internet e tente de novo.") from e
    if int(pedido.status) == 0:
        raise sefin.SemConexao("Sem resposta do serviço de emissão. Confira a internet e tente de novo.")
    return sefin.Resposta(int(pedido.status), str(pedido.responseText or "").encode("utf-8"))


def _so_pelo_servico(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> sefin.Resposta:
    raise sefin.SemConexao("No navegador a nota sai pelo serviço de emissão. Ligue a empresa à sua conta em Minha empresa.")


def iniciar(endereco: str, pasta: str) -> None:
    """`endereco`: o serviço de emissão (https://.../api). `pasta`: onde ficam os dados desta empresa."""
    os.makedirs(pasta, exist_ok=True)
    os.environ["NOTADIRETA_DADOS"] = pasta
    # Não há certificado no navegador, então o cofre não tem o que proteger.
    certificado.usar_cofre(lambda d: d, lambda d: d)
    consultas._json = _json_pelo_navegador
    banco = B.Banco()
    banco.gravar("servidor_procuracao", endereco)
    banco.gravar("modo_emissao", "procuracao")
    ponte.iniciar(emissor=emissao.Emissor(banco, transporte=_so_pelo_servico, transporte_remoto=_pelo_navegador), navegador=True)
