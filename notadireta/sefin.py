"""Conversa com a API do Sistema Nacional NFS-e (Sefin Nacional e ADN).

Protocolo (Manual dos Contribuintes - APIs do Emissor Público Nacional, v1.0, e
especificações OpenAPI dos serviços): HTTPS com certificado do cliente,
mensagens JSON em UTF-8 e o XML do documento compactado em GZip e codificado
em base64.

  POST /nfse                          envia a DPS assinada; 201 devolve a NFS-e
  GET  /nfse/{chave}                  consulta a NFS-e
  GET  /dps/{id}                      diz a chave da NFS-e gerada para a DPS
  HEAD /dps/{id}                      diz só se a NFS-e existe
  POST /nfse/{chave}/eventos          registra evento (cancelamento)
  GET  {adn}/parametrizacao/{mun}/convenio            situação do município
  GET  {adn}/parametrizacao/{mun}/{serv}/{comp}/aliquota   alíquota do ISS

Rejeição de regra de negócio chega como HTTP 400 com a lista de erros no corpo.
"""
from __future__ import annotations

import base64
import gzip
import http.client
import json
import socket
import ssl
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import quote, urlsplit

from . import marca
from .certificado import Certificado, contexto_tls

PRODUCAO = "1"
HOMOLOGACAO = "2"

# Endereços publicados em gov.br/nfse > Biblioteca > Documentação técnica >
# "APIs - Produção e Produção Restrita" (lidos em 23/12/2026). Em produção há dois
# ambientes: /SefinNacional (leiaute 1.01) e /v2 (leiaute 1.02, usado aqui).
ENDERECOS = {
    HOMOLOGACAO: {
        "sefin": "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional",
        "adn": "https://adn.producaorestrita.nfse.gov.br",
    },
    PRODUCAO: {
        "sefin": "https://sefin.nfse.gov.br/v2",
        "adn": "https://adn.nfse.gov.br",
    },
}
NOME_AMBIENTE = {PRODUCAO: "Produção", HOMOLOGACAO: "Homologação (testes)"}


@dataclass
class Mensagem:
    codigo: str = ""
    descricao: str = ""
    complemento: str = ""

    def __str__(self) -> str:
        texto = f"{self.codigo} - {self.descricao}" if self.codigo else self.descricao
        return f"{texto} ({self.complemento})" if self.complemento else texto


class SefinErro(Exception):
    """Falha na conversa com o governo, com texto que o usuário entende."""

    def __init__(self, texto: str, status: int = 0, mensagens: list[Mensagem] | None = None):
        super().__init__(texto)
        self.status = status
        self.mensagens = mensagens or []


class Rejeicao(SefinErro):
    """O governo recebeu e recusou o documento: `mensagens` traz os motivos."""


class SemConexao(SefinErro):
    """Não houve resposta: internet fora do ar, servidor indisponível ou tempo esgotado.

    Depois de um envio, significa que NÃO se sabe se a nota foi gerada: é preciso
    consultar pelo identificador da DPS antes de reenviar.
    """


@dataclass
class Resposta:
    status: int
    corpo: bytes = b""
    cabecalhos: dict = field(default_factory=dict)

    def json(self) -> dict:
        if not self.corpo.strip():
            return {}
        try:
            dado = json.loads(self.corpo.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return dado if isinstance(dado, dict) else {"lista": dado}


@dataclass
class Emitida:
    chave: str
    xml: bytes               # NFS-e assinada pela Sefin
    id_dps: str = ""
    alertas: list[Mensagem] = field(default_factory=list)
    ambiente: str = ""
    processada_em: str = ""


Transporte = Callable[[str, str, bytes | None, dict], Resposta]


def compacta(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode("ascii")


def descompacta(texto: str) -> bytes:
    try:
        return gzip.decompress(base64.b64decode(texto))
    except (OSError, ValueError, EOFError) as e:
        raise SefinErro(f"A resposta do governo veio em formato inesperado: {e}") from e


def _mensagens(dado) -> list[Mensagem]:
    """Lê erros/alertas, que chegam como lista ou como objeto único, com as
    chaves em minúsculas (Sefin) ou com inicial maiúscula (ADN)."""
    if not dado:
        return []
    if isinstance(dado, dict):
        dado = [dado]
    saida = []
    for m in dado:
        if isinstance(m, str):
            saida.append(Mensagem(descricao=m))
        elif isinstance(m, dict):
            pega = lambda *nomes: next((str(m[n]) for n in nomes if m.get(n)), "")  # noqa: E731
            saida.append(Mensagem(
                pega("codigo", "Codigo"), pega("descricao", "Descricao"), pega("complemento", "Complemento"),
            ))
    return saida


def _texto_rejeicao(mensagens: list[Mensagem]) -> str:
    if not mensagens:
        return "O governo recusou o documento sem informar o motivo."
    if len(mensagens) == 1:
        return f"O governo recusou a nota: {mensagens[0]}"
    return "O governo recusou a nota:\n" + "\n".join(f"- {m}" for m in mensagens)


class Cliente:
    def __init__(
        self, cert: Certificado | None, ambiente: str = HOMOLOGACAO,
        enderecos: dict | None = None, transporte: Transporte | None = None, espera: float = 60.0,
    ):
        if ambiente not in ENDERECOS:
            raise ValueError("Ambiente deve ser '1' (produção) ou '2' (homologação).")
        self.ambiente = ambiente
        self.enderecos = dict(ENDERECOS[ambiente])
        if enderecos:
            self.enderecos.update({k: v.rstrip("/") for k, v in enderecos.items() if v})
        self.espera = espera
        self._cert = cert
        self._ctx: ssl.SSLContext | None = None
        self._transporte = transporte or self._http

    # --- transporte -----------------------------------------------------------
    def _contexto(self) -> ssl.SSLContext:
        if self._ctx is None:
            if self._cert is None:
                raise SefinErro("Cadastre o certificado digital antes de falar com o governo.")
            self._ctx = contexto_tls(self._cert)
        return self._ctx

    def _http(self, metodo: str, url: str, corpo: bytes | None, cabecalhos: dict) -> Resposta:
        partes = urlsplit(url)
        caminho = partes.path + (f"?{partes.query}" if partes.query else "")
        con = http.client.HTTPSConnection(partes.hostname, partes.port or 443, context=self._contexto(), timeout=self.espera)
        try:
            con.request(metodo, caminho, body=corpo, headers=cabecalhos)
            r = con.getresponse()
            dados = r.read()
            return Resposta(r.status, dados, {k.lower(): v for k, v in r.getheaders()})
        except ssl.SSLCertVerificationError as e:
            raise SemConexao(f"Não foi possível confirmar a identidade do servidor do governo: {e.verify_message}") from e
        except ssl.SSLError as e:
            raise SemConexao(
                "O servidor do governo recusou a conexão segura. Em geral é o certificado digital: "
                f"vencido, revogado ou fora do padrão ICP-Brasil. ({e.reason or e})"
            ) from e
        except socket.timeout as e:
            raise SemConexao("O servidor do governo demorou demais para responder.") from e
        except (OSError, http.client.HTTPException) as e:
            raise SemConexao(f"Sem conexão com o servidor do governo: {e}") from e
        finally:
            con.close()

    def _chama(self, metodo: str, url: str, dado: dict | None = None) -> Resposta:
        cab = {"Accept": "application/json", "User-Agent": f"{marca.PASTA}/{marca.VERSAO}"}
        corpo = None
        if dado is not None:
            corpo = json.dumps(dado).encode("utf-8")
            cab["Content-Type"] = "application/json"
        return self._transporte(metodo, url, corpo, cab)

    def _falha(self, r: Resposta, acao: str) -> SefinErro:
        j = r.json()
        msgs = _mensagens(j.get("erros") or j.get("erro") or j.get("Erros"))
        if r.status == 400 or (msgs and r.status in (404, 422)):
            return Rejeicao(_texto_rejeicao(msgs) if msgs else f"O governo recusou o pedido ({acao}).", r.status, msgs)
        if r.status in (401, 403):
            return SefinErro(
                "O governo não aceitou o certificado digital nesta operação. Confira se ele está válido, "
                "se é ICP-Brasil e se pertence à empresa (ou tem procuração).", r.status, msgs,
            )
        if r.status == 404:
            return SefinErro(f"Não encontrado no governo ({acao}).", r.status, msgs)
        if r.status == 429:
            return SemConexao("O governo pediu para aguardar: muitas chamadas em pouco tempo.", r.status)
        if r.status >= 500:
            return SemConexao(f"O servidor do governo está com problema no momento (erro {r.status}).", r.status)
        return SefinErro(f"Resposta inesperada do governo ({acao}): HTTP {r.status}.", r.status, msgs)

    # --- NFS-e ----------------------------------------------------------------
    def emitir(self, xml_dps_assinada: bytes) -> Emitida:
        """Envia a DPS. Devolve a NFS-e gerada ou lança Rejeicao/SemConexao/SefinErro."""
        r = self._chama("POST", f"{self.enderecos['sefin']}/nfse", {"dpsXmlGZipB64": compacta(xml_dps_assinada)})
        if r.status not in (200, 201):
            raise self._falha(r, "envio da nota")
        j = r.json()
        if not j.get("nfseXmlGZipB64") or not j.get("chaveAcesso"):
            raise SefinErro("O governo respondeu ao envio sem a nota gerada.", r.status)
        return Emitida(
            chave=str(j["chaveAcesso"]),
            xml=descompacta(j["nfseXmlGZipB64"]),
            id_dps=str(j.get("idDps") or j.get("idDPS") or ""),
            alertas=_mensagens(j.get("alertas")),
            ambiente=str(j.get("tipoAmbiente") or ""),
            processada_em=str(j.get("dataHoraProcessamento") or ""),
        )

    def consultar_nfse(self, chave: str) -> bytes:
        """XML da NFS-e pela chave de acesso."""
        r = self._chama("GET", f"{self.enderecos['sefin']}/nfse/{quote(chave)}")
        if r.status != 200:
            raise self._falha(r, "consulta da nota")
        j = r.json()
        if not j.get("nfseXmlGZipB64"):
            raise SefinErro("O governo respondeu à consulta sem o XML da nota.", r.status)
        return descompacta(j["nfseXmlGZipB64"])

    def chave_da_dps(self, id_dps: str) -> str | None:
        """Chave da NFS-e gerada para a DPS; None quando a DPS não gerou nota.

        É a consulta a fazer depois de um envio sem resposta, antes de reenviar.
        """
        r = self._chama("GET", f"{self.enderecos['sefin']}/dps/{quote(id_dps)}")
        if r.status == 200:
            return str(r.json().get("chaveAcesso") or "") or None
        if r.status == 404:
            return None
        raise self._falha(r, "consulta da DPS")

    def registrar_evento(self, chave: str, xml_pedido_assinado: bytes) -> bytes:
        """Registra um evento (ex.: cancelamento). Devolve o XML do evento gerado."""
        r = self._chama(
            "POST", f"{self.enderecos['sefin']}/nfse/{quote(chave)}/eventos",
            {"pedidoRegistroEventoXmlGZipB64": compacta(xml_pedido_assinado)},
        )
        if r.status not in (200, 201):
            raise self._falha(r, "registro do evento")
        j = r.json()
        if not j.get("eventoXmlGZipB64"):
            raise SefinErro("O governo aceitou o pedido mas não devolveu o evento.", r.status)
        return descompacta(j["eventoXmlGZipB64"])

    # --- Parâmetros municipais (ADN) --------------------------------------------
    def convenio(self, municipio: str) -> dict:
        """Situação do município no Sistema Nacional (parametrosConvenio)."""
        r = self._chama("GET", f"{self.enderecos['adn']}/parametrizacao/{quote(municipio)}/convenio")
        if r.status != 200:
            raise self._falha(r, "consulta do município")
        return r.json().get("parametrosConvenio") or {}

    def aliquotas(self, municipio: str, servico: str, competencia: str) -> dict:
        """Alíquotas do ISS do município para o serviço (competência AAAA-MM-DD)."""
        url = f"{self.enderecos['adn']}/parametrizacao/{quote(municipio)}/{quote(servico)}/{quote(competencia)}/aliquota"
        r = self._chama("GET", url)
        if r.status != 200:
            raise self._falha(r, "consulta de alíquota")
        return r.json().get("aliquotas") or {}

    def testar(self, municipio: str) -> str:
        """Faz uma consulta simples para provar que conexão e certificado funcionam.

        Devolve um texto de sucesso; lança SefinErro com o motivo quando falha.
        """
        dados = self.convenio(municipio)
        return (
            f"Conexão com o governo funcionando ({NOME_AMBIENTE[self.ambiente]}). "
            + ("O município respondeu à consulta." if dados else "O município não tem parâmetros cadastrados.")
        )
