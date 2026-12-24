"""O lado do aplicativo na emissão por procuração.

`ClienteRemoto` tem as mesmas operações de `sefin.Cliente`, mas em vez de falar
com o governo fala com o serviço de procuração (notadireta/servidor), que
confere, assina com o certificado da procuradora e repassa. Os erros voltam
nos mesmos tipos (Rejeicao, SemConexao, SefinErro), então o resto do programa
não muda.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode, urlsplit

from . import marca, sefin
from .certificado import contexto_padrao

LOCAIS = ("127.0.0.1", "localhost")


class VinculoErro(sefin.SefinErro):
    """O serviço não reconhece este aparelho ou esta conta: é preciso vincular de novo."""


def confere_endereco(endereco: str) -> str:
    """Só https: a chave do aparelho não pode trafegar aberta. A exceção é a própria máquina."""
    endereco = (endereco or "").strip().rstrip("/")
    u = urlsplit(endereco)
    if not u.hostname or u.scheme not in ("https", "http") or (u.scheme == "http" and u.hostname not in LOCAIS):
        raise sefin.SefinErro("O endereço do serviço de emissão deve começar com https://")
    return endereco


def _http(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict, espera: float = 90.0) -> sefin.Resposta:
    pedido = urllib.request.Request(url, data=corpo, method=metodo, headers=cabecalhos)
    contexto = contexto_padrao() if url.startswith("https") else None
    try:
        with urllib.request.urlopen(pedido, timeout=espera, context=contexto) as r:
            return sefin.Resposta(r.status, r.read())
    except urllib.error.HTTPError as e:
        return sefin.Resposta(e.code, e.read())
    except (urllib.error.URLError, OSError) as e:
        raise sefin.SemConexao(f"Sem resposta do serviço de emissão: {getattr(e, 'reason', e)}") from e


def transporte_local(servico) -> sefin.Transporte:
    """Liga o aplicativo direto a um serviço na mesma memória (testes e demonstração)."""
    def leva(metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> sefin.Resposta:
        u = urlsplit(url)
        consulta = dict(par.split("=", 1) for par in u.query.split("&") if "=" in par)
        status, dado = servico.atender(metodo, u.path, consulta, corpo or b"", cabecalhos.get("Authorization", ""))
        return sefin.Resposta(status, json.dumps(dado).encode("utf-8"))
    return leva


def _chama(transporte, metodo: str, url: str, dado: dict | None = None, chave: str = "") -> dict:
    cab = {"Accept": "application/json", "User-Agent": f"{marca.PASTA}/{marca.VERSAO}"}
    if chave:
        cab["Authorization"] = "Bearer " + chave
    corpo = None
    if dado is not None:
        corpo = json.dumps(dado).encode("utf-8")
        cab["Content-Type"] = "application/json"
    r = (transporte or _http)(metodo, url, corpo, cab)
    j = r.json()
    if 200 <= r.status < 300:
        return j
    texto = str(j.get("texto") or f"O serviço de emissão respondeu com erro {r.status}.")
    msgs = [sefin.Mensagem(str(m.get("codigo") or ""), str(m.get("descricao") or ""), str(m.get("complemento") or ""))
            for m in (j.get("mensagens") or []) if isinstance(m, dict)]
    erro = j.get("erro")
    if erro == "rejeicao":
        raise sefin.Rejeicao(texto, r.status, msgs)
    if erro == "sem_conexao" or (not erro and r.status >= 500):
        raise sefin.SemConexao(texto, r.status)
    if erro in ("nao_autorizado", "conta_bloqueada"):
        raise VinculoErro(texto, r.status)
    if erro == "pedido_invalido" and msgs:
        raise sefin.SefinErro(texto + " " + "; ".join(m.descricao for m in msgs[:3]), r.status, msgs)
    raise sefin.SefinErro(texto, r.status, msgs)


def sobre(endereco: str, transporte=None) -> dict:
    """Quem é a procuradora deste serviço (nome e CNPJ a autorizar no portal da Receita)."""
    return _chama(transporte, "GET", confere_endereco(endereco) + "/v1/sobre")


def ativar(endereco: str, cnpj: str, codigo: str, aparelho: str = "", transporte=None) -> dict:
    return _chama(transporte, "POST", confere_endereco(endereco) + "/v1/ativar", {"cnpj": cnpj, "codigo": codigo, "aparelho": aparelho})


class ClienteRemoto:
    def __init__(self, endereco: str, chave: str, ambiente: str = sefin.HOMOLOGACAO, transporte: sefin.Transporte | None = None):
        if ambiente not in sefin.ENDERECOS:
            raise ValueError("Ambiente deve ser '1' (produção) ou '2' (homologação).")
        self.endereco, self.chave, self.ambiente, self._transporte = confere_endereco(endereco), chave, ambiente, transporte

    def _pede(self, metodo: str, caminho: str, dado: dict | None = None, **consulta) -> dict:
        url = self.endereco + "/v1/" + caminho
        if metodo == "GET":
            url += "?" + urlencode({"ambiente": self.ambiente, **consulta})
        elif dado is not None:
            dado = {"ambiente": self.ambiente, **dado}
        return _chama(self._transporte, metodo, url, dado, self.chave)

    def emitir(self, xml_dps: bytes) -> sefin.Emitida:
        """Envia a DPS sem assinatura; o serviço assina e repassa ao governo."""
        j = self._pede("POST", "nfse", {"xml": sefin.compacta(xml_dps)})
        if not j.get("xml") or not j.get("chave"):
            raise sefin.SefinErro("O serviço de emissão respondeu sem a nota gerada.")
        return sefin.Emitida(
            chave=str(j["chave"]), xml=sefin.descompacta(j["xml"]), id_dps=str(j.get("id_dps") or ""),
            alertas=[sefin.Mensagem(str(m.get("codigo") or ""), str(m.get("descricao") or ""), str(m.get("complemento") or "")) for m in j.get("alertas") or []],
            ambiente=str(j.get("ambiente") or ""), processada_em=str(j.get("processada_em") or ""),
        )

    def consultar_nfse(self, chave: str) -> bytes:
        return sefin.descompacta(self._pede("GET", f"nfse/{quote(chave)}")["xml"])

    def chave_da_dps(self, id_dps: str) -> str | None:
        return self._pede("GET", f"dps/{quote(id_dps)}").get("chave") or None

    def registrar_evento(self, chave: str, xml_pedido: bytes) -> bytes:
        return sefin.descompacta(self._pede("POST", f"nfse/{quote(chave)}/eventos", {"xml": sefin.compacta(xml_pedido)})["xml"])

    def convenio(self, municipio: str) -> dict:
        return self._pede("GET", f"parametrizacao/{quote(municipio)}/convenio").get("parametrosConvenio") or {}

    def aliquotas(self, municipio: str, servico: str, competencia: str) -> dict:
        return self._pede("GET", f"parametrizacao/{quote(municipio)}/{quote(servico)}/{quote(competencia)}/aliquota").get("aliquotas") or {}

    def testar(self, municipio: str) -> str:
        return str(self._pede("GET", "teste", municipio=municipio).get("texto") or "")

    def desvincular(self) -> None:
        self._pede("DELETE", "aparelho")
