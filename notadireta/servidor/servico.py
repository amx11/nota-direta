"""O que o serviço de procuração faz com cada pedido do aplicativo.

Regra de segurança que tudo aqui protege: o certificado da procuradora só
assina documento do CNPJ dono da conta. Cada pedido passa por estas travas,
nesta ordem, antes de qualquer assinatura:

  1. o aparelho apresenta a chave recebida na ativação (conta ativa);
  2. o XML não tem DOCTYPE nem assinatura e cabe no tamanho máximo;
  3. o prestador, o identificador da DPS e a chave da nota são do CNPJ da conta;
  4. o XML passa no esquema oficial.

O governo ainda confere, do lado dele, se a procuração existe (regra E0718).
"""
from __future__ import annotations

import hashlib
import json
import logging
from urllib.parse import unquote

from .. import assinatura, dps, eventos, marca, sefin, xmlu
from ..certificado import Certificado, CertificadoErro
from ..documentos import formata_documento
from .guarda import ATIVA, Guarda, GuardaErro

registro_log = logging.getLogger("notadireta.servidor")
NS = dps.NS
TAMANHO_MAXIMO = 400_000  # bytes de um XML; uma DPS comum tem de 2 a 6 mil


class Recusa(Exception):
    """Pedido que o serviço não atende. `erro` é o código lido pelo aplicativo."""

    def __init__(self, status: int, erro: str, texto: str, mensagens: list | None = None):
        super().__init__(texto)
        self.status, self.erro, self.texto, self.mensagens = status, erro, texto, mensagens or []


def _q(nome: str) -> str:
    return f"{{{NS}}}{nome}"


def _analisa(xml: bytes):
    if len(xml) > TAMANHO_MAXIMO:
        raise Recusa(413, "pedido_invalido", "O documento é grande demais.")
    baixo = xml.lower()
    if b"<!doctype" in baixo or b"<!entity" in baixo:
        raise Recusa(400, "pedido_invalido", "O documento tem declarações que o serviço não aceita.")
    try:
        return xmlu.analisa(xml)
    except Exception as e:
        raise Recusa(400, "pedido_invalido", "O documento não é um XML válido.") from e


def _sem_assinatura(raiz) -> None:
    for e in raiz.iter():
        if isinstance(e.tag, str) and e.tag.endswith("}Signature"):
            raise Recusa(400, "pedido_invalido", "O documento já veio assinado. O serviço só assina documento sem assinatura.")


def conferir_dps(xml: bytes, cnpj: str, ambiente: str):
    """Devolve a DPS pronta para assinar, ou lança Recusa. Não fala com o governo."""
    raiz = _analisa(xml)
    inf = raiz.find(_q("infDPS")) if raiz.tag == _q("DPS") else None
    if inf is None:
        raise Recusa(400, "pedido_invalido", "O documento não é uma DPS.")
    _sem_assinatura(raiz)
    if inf.findtext(_q("tpEmit")) != "1":
        raise Recusa(403, "nao_pertence", "Só é aceita a nota emitida pelo próprio prestador do serviço.")
    prestador = inf.findtext(f"{_q('prest')}/{_q('CNPJ')}") or ""
    if prestador != cnpj or (inf.get("Id") or "")[11:25] != cnpj:
        raise Recusa(403, "nao_pertence", f"A nota é de outro CNPJ. Este vínculo só emite para {formata_documento(cnpj)}.")
    if inf.findtext(_q("tpAmb")) != ambiente:
        raise Recusa(400, "pedido_invalido", "O ambiente escrito na nota é diferente do ambiente pedido.")
    falhas = dps.conferir_esquema(raiz)
    if falhas:
        raise Recusa(400, "pedido_invalido", "A nota não passou na conferência do formato oficial.", [{"codigo": "", "descricao": f, "complemento": ""} for f in falhas[:10]])
    return raiz


def conferir_evento(xml: bytes, cnpj: str, chave: str, ambiente: str):
    """Devolve o pedido de cancelamento pronto para assinar, ou lança Recusa."""
    raiz = _analisa(xml)
    inf = raiz.find(_q("infPedReg")) if raiz.tag == _q("pedRegEvento") else None
    if inf is None:
        raise Recusa(400, "pedido_invalido", "O documento não é um pedido de registro de evento.")
    _sem_assinatura(raiz)
    confere_chave(chave, cnpj)
    if inf.findtext(_q("CNPJAutor")) != cnpj or inf.findtext(_q("chNFSe")) != chave:
        raise Recusa(403, "nao_pertence", "O pedido é de outro CNPJ ou de outra nota.")
    if inf.find(_q("e101101")) is None:
        raise Recusa(400, "pedido_invalido", "Este serviço só registra cancelamento de nota.")
    if inf.findtext(_q("tpAmb")) != ambiente:
        raise Recusa(400, "pedido_invalido", "O ambiente escrito no pedido é diferente do ambiente pedido.")
    falhas = eventos.conferir_esquema(raiz)
    if falhas:
        raise Recusa(400, "pedido_invalido", "O pedido não passou na conferência do formato oficial.", [{"codigo": "", "descricao": f, "complemento": ""} for f in falhas[:10]])
    return raiz


def confere_chave(chave: str, cnpj: str) -> None:
    """A chave de acesso traz o CNPJ do emitente nas posições 10 a 23."""
    if not eventos.chave_valida(chave) or chave[9:23] != cnpj:
        raise Recusa(403, "nao_pertence", "Esta nota não é do CNPJ deste vínculo.")


def _msgs(mensagens) -> list[dict]:
    return [{"codigo": m.codigo, "descricao": m.descricao, "complemento": m.complemento} for m in mensagens]


class Servico:
    def __init__(self, guarda: Guarda, cert: Certificado, transporte: sefin.Transporte | None = None,
                 enderecos: dict | None = None, perfil: str = "sha256", ambientes: tuple = (sefin.PRODUCAO, sefin.HOMOLOGACAO)):
        self.guarda, self.cert, self.perfil, self.ambientes = guarda, cert, perfil, tuple(ambientes)
        self._transporte, self._enderecos, self._clientes = transporte, enderecos or {}, {}
        # Sem validador de esquema o serviço assinaria qualquer coisa bem formada: não liga.
        if not dps.conferir_esquema(xmlu.E(NS, "DPS")) or not eventos.conferir_esquema(xmlu.E(NS, "pedRegEvento")):
            raise RuntimeError("Falta o validador de esquema XML (pacote lxml ou xmlschema). O serviço não liga sem ele.")

    def cliente(self, ambiente: str) -> sefin.Cliente:
        if ambiente not in self._clientes:
            self._clientes[ambiente] = sefin.Cliente(self.cert, ambiente, enderecos=self._enderecos.get(ambiente), transporte=self._transporte)
        return self._clientes[ambiente]

    # --- entrada única: usada pela porta HTTP e, na demonstração, direto pelo aplicativo ------
    def atender(self, metodo: str, caminho: str, consulta: dict | None = None, corpo: bytes = b"", autorizacao: str = "") -> tuple[int, dict]:
        try:
            partes = [unquote(p) for p in caminho.strip("/").split("/")]
            return 200, self._rota(metodo.upper(), partes, consulta or {}, corpo or b"", autorizacao or "")
        except Recusa as r:
            return r.status, {"erro": r.erro, "texto": r.texto, "mensagens": r.mensagens}
        except sefin.Rejeicao as e:
            return 422, {"erro": "rejeicao", "texto": str(e), "mensagens": _msgs(e.mensagens)}
        except sefin.SemConexao as e:
            return 504, {"erro": "sem_conexao", "texto": str(e), "mensagens": []}
        except sefin.SefinErro as e:
            texto = str(e)
            if e.status in (401, 403):
                texto = "O governo não aceitou o certificado do serviço de emissão. O problema é do serviço, não do seu cadastro: avise o suporte."
            return 502, {"erro": "governo", "texto": texto, "mensagens": _msgs(e.mensagens), "status_governo": e.status}
        except (CertificadoErro, assinatura.AssinaturaErro) as e:
            registro_log.error("certificado do serviço: %s", e)
            return 503, {"erro": "certificado", "texto": "O serviço de emissão está sem certificado válido no momento. Avise o suporte.", "mensagens": []}
        except Exception:
            registro_log.exception("falha interna em %s %s", metodo, caminho)
            return 500, {"erro": "interno", "texto": "O serviço de emissão teve uma falha interna.", "mensagens": []}

    def _rota(self, metodo: str, p: list[str], consulta: dict, corpo: bytes, autorizacao: str) -> dict:
        if p[:1] != ["v1"]:
            raise Recusa(404, "nao_encontrado", "Endereço desconhecido.")
        p = p[1:]
        if metodo == "GET" and p == ["sobre"]:
            return self.sobre()
        if metodo == "POST" and p == ["ativar"]:
            return self._ativar(self._json(corpo))
        chave_aparelho = autorizacao[7:].strip() if autorizacao[:7].lower() == "bearer " else ""
        conta = self.guarda.conta_da_chave(chave_aparelho)
        if not conta:
            raise Recusa(401, "nao_autorizado", "Este aparelho não está vinculado. Faça o vínculo de novo.")
        if conta["situacao"] != ATIVA:
            raise Recusa(403, "conta_bloqueada", "A conta está bloqueada no serviço de emissão. Fale com o suporte.")
        cnpj = conta["cnpj"]
        if metodo == "GET" and p == ["conta"]:
            return {"cnpj": cnpj, "nome": conta["nome"], "situacao": conta["situacao"]}
        if metodo == "DELETE" and p == ["aparelho"]:
            self.guarda.desligar(chave_aparelho)
            self.guarda.registrar(cnpj, "desvincular", "", "", "feito")
            return {}
        dado = self._json(corpo) if metodo == "POST" else {}
        ambiente = str((dado if metodo == "POST" else consulta).get("ambiente") or "")
        if ambiente not in self.ambientes:
            raise Recusa(400, "pedido_invalido", "Ambiente não atendido por este serviço.")
        if metodo == "POST" and p == ["nfse"]:
            return self._emitir(conta, ambiente, self._xml(dado))
        if metodo == "POST" and len(p) == 3 and p[0] == "nfse" and p[2] == "eventos":
            return self._evento(cnpj, ambiente, p[1], self._xml(dado))
        if metodo == "GET" and len(p) == 2 and p[0] == "nfse":
            confere_chave(p[1], cnpj)
            return {"xml": sefin.compacta(self.cliente(ambiente).consultar_nfse(p[1]))}
        if metodo == "GET" and len(p) == 2 and p[0] == "dps":
            if p[1][11:25] != cnpj:
                raise Recusa(403, "nao_pertence", "Esta nota não é do CNPJ deste vínculo.")
            return {"chave": self.cliente(ambiente).chave_da_dps(p[1]) or ""}
        if metodo == "GET" and len(p) == 3 and p[0] == "parametrizacao" and p[2] == "convenio":
            return {"parametrosConvenio": self.cliente(ambiente).convenio(p[1])}
        if metodo == "GET" and len(p) == 5 and p[0] == "parametrizacao" and p[4] == "aliquota":
            return {"aliquotas": self.cliente(ambiente).aliquotas(p[1], p[2], p[3])}
        if metodo == "GET" and p == ["teste"]:
            return {"texto": self.cliente(ambiente).testar(str(consulta.get("municipio") or ""))}
        raise Recusa(404, "nao_encontrado", "Endereço desconhecido.")

    @staticmethod
    def _json(corpo: bytes) -> dict:
        try:
            dado = json.loads(corpo.decode("utf-8")) if corpo.strip() else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise Recusa(400, "pedido_invalido", "O pedido não está em JSON.") from e
        if not isinstance(dado, dict):
            raise Recusa(400, "pedido_invalido", "O pedido não está no formato esperado.")
        return dado

    @staticmethod
    def _xml(dado: dict) -> bytes:
        try:
            return sefin.descompacta(str(dado.get("xml") or ""))
        except Exception as e:
            raise Recusa(400, "pedido_invalido", "O documento do pedido não pôde ser lido.") from e

    # --- operações ------------------------------------------------------------------------
    def sobre(self) -> dict:
        """Quem é a procuradora: é este nome e este CNPJ que o cliente autoriza no portal da Receita."""
        return {
            "servico": marca.NOME, "versao": marca.VERSAO, "ambientes": list(self.ambientes),
            "procurador": {"nome": self.cert.titular, "documento": formata_documento(self.cert.documento),
                           "valido_ate": self.cert.valido_ate.strftime("%d/%m/%Y"), "vencido": self.cert.vencido()},
        }

    def _ativar(self, dado: dict) -> dict:
        try:
            chave = self.guarda.ativar(str(dado.get("cnpj") or ""), str(dado.get("codigo") or ""), str(dado.get("aparelho") or ""))
        except GuardaErro as e:
            raise Recusa(429 if e.motivo == "travada" else 403, "ativacao", str(e)) from e
        conta = self.guarda.conta_da_chave(chave)
        self.guarda.registrar(conta["cnpj"], "vincular", "", "", "feito", str(dado.get("aparelho") or "")[:60])
        return {"chave": chave, "conta": {"cnpj": conta["cnpj"], "nome": conta["nome"]}, "procurador": self.sobre()["procurador"]}

    def _emitir(self, conta: dict, ambiente: str, xml: bytes) -> dict:
        cnpj = conta["cnpj"]
        try:
            raiz = conferir_dps(xml, cnpj, ambiente)
        except Recusa as r:
            self.guarda.registrar(cnpj, "emitir", ambiente, "", "recusada_aqui", r.texto)
            raise
        if self.guarda.enviadas_hoje(cnpj) >= conta["limite_dia"]:
            raise Recusa(429, "limite", f"Esta conta atingiu o limite de {conta['limite_dia']} notas por dia.")
        if self.cert.vencido():
            raise CertificadoErro("certificado da procuradora vencido")
        ident = raiz.find(_q("infDPS")).get("Id")
        assinatura.assinar(raiz, ident, self.cert, self.perfil)
        assinado = dps.xml_bytes(raiz)
        resumo = hashlib.sha256(assinado).hexdigest()
        try:
            emitida = self.cliente(ambiente).emitir(assinado)
        except sefin.Rejeicao as e:
            self.guarda.registrar(cnpj, "emitir", ambiente, ident, "rejeitada", " ".join(m.codigo for m in e.mensagens) or str(e), resumo)
            raise
        except sefin.SemConexao as e:
            self.guarda.registrar(cnpj, "emitir", ambiente, ident, "sem_resposta", str(e), resumo)
            raise
        except sefin.SefinErro as e:
            self.guarda.registrar(cnpj, "emitir", ambiente, ident, "falha", str(e), resumo)
            raise
        self.guarda.registrar(cnpj, "emitir", ambiente, ident, "autorizada", emitida.chave, resumo)
        return {"chave": emitida.chave, "xml": sefin.compacta(emitida.xml), "id_dps": emitida.id_dps or ident,
                "alertas": _msgs(emitida.alertas), "ambiente": emitida.ambiente, "processada_em": emitida.processada_em}

    def _evento(self, cnpj: str, ambiente: str, chave: str, xml: bytes) -> dict:
        raiz = conferir_evento(xml, cnpj, chave, ambiente)
        if self.cert.vencido():
            raise CertificadoErro("certificado da procuradora vencido")
        assinatura.assinar(raiz, raiz.find(_q("infPedReg")).get("Id"), self.cert, self.perfil)
        assinado = dps.xml_bytes(raiz)
        resumo = hashlib.sha256(assinado).hexdigest()
        try:
            evento = self.cliente(ambiente).registrar_evento(chave, assinado)
        except sefin.SefinErro as e:
            self.guarda.registrar(cnpj, "cancelar", ambiente, chave, "rejeitada" if isinstance(e, sefin.Rejeicao) else "falha", str(e), resumo)
            raise
        self.guarda.registrar(cnpj, "cancelar", ambiente, chave, "registrado", "", resumo)
        return {"xml": sefin.compacta(evento)}
