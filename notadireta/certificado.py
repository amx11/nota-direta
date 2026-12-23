"""Certificado digital A1 (arquivo .pfx/.p12): leitura, identificação do titular,
guarda protegida no computador e contexto de conexão com o governo.

A API do Sistema Nacional NFS-e exige certificado ICP-Brasil tanto na conexão
(TLS com autenticação mútua) quanto na assinatura da DPS (Anexo I, regras
E1200 a E1209 e E0714 a E0718).
"""
from __future__ import annotations

import base64
import ctypes
import datetime as dt
import os
import re
import secrets
import ssl
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from . import marca
from .documentos import limpa_cnpj, so_digitos, valida_cnpj, valida_cpf

# OIDs da ICP-Brasil dentro do "nome alternativo" do certificado (DOC-ICP-04).
OID_PF_DADOS = "2.16.76.1.3.1"        # e-CPF: nascimento (8) + CPF (11) + ...
OID_PJ_RESPONSAVEL = "2.16.76.1.3.4"  # e-CNPJ: nascimento (8) + CPF do responsável (11) + ...
OID_PJ_CNPJ = "2.16.76.1.3.3"         # e-CNPJ: CNPJ (14)


class CertificadoErro(Exception):
    """Problema com o certificado, com texto que o usuário entende."""


@dataclass
class Certificado:
    chave: rsa.RSAPrivateKey
    cert: x509.Certificate
    cadeia: list[x509.Certificate] = field(default_factory=list)

    @property
    def titular(self) -> str:
        cn = self.cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
        nome = str(cn[0].value) if cn else ""
        # O padrão ICP-Brasil é "NOME DO TITULAR:documento".
        return nome.split(":")[0].strip()

    @property
    def emissor(self) -> str:
        cn = self.cert.issuer.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
        return str(cn[0].value) if cn else ""

    @property
    def documento(self) -> str:
        """CNPJ (e-CNPJ) ou CPF (e-CPF) do titular, sem pontuação."""
        return _documento_do_certificado(self.cert)[0]

    @property
    def tipo(self) -> str:
        """'PJ' para e-CNPJ, 'PF' para e-CPF."""
        return _documento_do_certificado(self.cert)[1]

    @property
    def cpf_responsavel(self) -> str:
        """CPF do responsável pelo e-CNPJ (vazio no e-CPF ou quando não consta)."""
        dados = _outros_nomes(self.cert).get(OID_PJ_RESPONSAVEL, "")
        cpf = dados[8:19]
        return cpf if valida_cpf(cpf) else ""

    @property
    def valido_de(self) -> dt.datetime:
        return self.cert.not_valid_before_utc

    @property
    def valido_ate(self) -> dt.datetime:
        return self.cert.not_valid_after_utc

    def dias_para_vencer(self, agora: dt.datetime | None = None) -> int:
        agora = agora or dt.datetime.now(dt.timezone.utc)
        return (self.valido_ate - agora).days

    def vencido(self, agora: dt.datetime | None = None) -> bool:
        agora = agora or dt.datetime.now(dt.timezone.utc)
        return not (self.valido_de <= agora <= self.valido_ate)

    def cert_der(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.DER)

    def cert_base64(self) -> str:
        return base64.b64encode(self.cert_der()).decode("ascii")


def _texto_der(valor: bytes) -> str:
    """Lê o conteúdo de um otherName: um valor ASN.1 simples (OCTET STRING,
    PrintableString, UTF8String, IA5String), às vezes embrulhado em [0]."""
    b = valor
    for _ in range(3):
        if len(b) < 2:
            return ""
        marca_, tam = b[0], b[1]
        ini = 2
        if tam & 0x80:
            n = tam & 0x7F
            tam = int.from_bytes(b[2:2 + n], "big")
            ini = 2 + n
        corpo = b[ini:ini + tam]
        if marca_ in (0x04, 0x0C, 0x13, 0x16, 0x14, 0x1E):
            return corpo.decode("latin-1", "replace")
        b = corpo  # embrulho ([0] EXPLICIT ou SEQUENCE): desce um nível
    return ""


def _outros_nomes(cert: x509.Certificate) -> dict[str, str]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return {}
    saida = {}
    for nome in san:
        if isinstance(nome, x509.OtherName):
            saida[nome.type_id.dotted_string] = _texto_der(nome.value)
    return saida


def _documento_do_certificado(cert: x509.Certificate) -> tuple[str, str]:
    outros = _outros_nomes(cert)
    cnpj = limpa_cnpj(outros.get(OID_PJ_CNPJ, ""))
    if valida_cnpj(cnpj):
        return cnpj, "PJ"
    cpf = so_digitos(outros.get(OID_PF_DADOS, "")[8:19])
    if valida_cpf(cpf):
        return cpf, "PF"
    # Reserva: o nome comum termina em ":CNPJ" ou ":CPF".
    cn = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    m = re.search(r":\s*([0-9A-Z]{14}|\d{11})\s*$", str(cn[0].value) if cn else "")
    if m:
        doc = m.group(1)
        if len(doc) == 14 and valida_cnpj(doc):
            return doc, "PJ"
        if len(doc) == 11 and valida_cpf(doc):
            return doc, "PF"
    return "", ""


def carregar_pfx(origem: str | os.PathLike | bytes, senha: str) -> Certificado:
    """Abre um certificado A1. Lança CertificadoErro com o motivo em português."""
    if isinstance(origem, (bytes, bytearray)):
        dados = bytes(origem)
    else:
        try:
            dados = Path(origem).read_bytes()
        except OSError as e:
            raise CertificadoErro(f"Não foi possível ler o arquivo do certificado: {e.strerror or e}") from e
    try:
        chave, cert, cadeia = pkcs12.load_key_and_certificates(dados, (senha or "").encode("utf-8"))
    except ValueError as e:
        texto = str(e).lower()
        if "password" in texto or "mac" in texto or "invalid" in texto:
            raise CertificadoErro(
                "A senha do certificado não confere, ou o arquivo não é um certificado .pfx/.p12 válido."
            ) from e
        raise CertificadoErro(f"O arquivo do certificado não pôde ser aberto: {e}") from e
    if chave is None or cert is None:
        raise CertificadoErro("O arquivo não contém o certificado com a chave privada (precisa ser o A1 completo).")
    if not isinstance(chave, rsa.RSAPrivateKey):
        raise CertificadoErro("O certificado usa um tipo de chave que a NFS-e não aceita (é preciso RSA).")
    c = Certificado(chave=chave, cert=cert, cadeia=list(cadeia or []))
    if not c.documento:
        raise CertificadoErro(
            "Este certificado não traz CNPJ nem CPF no padrão ICP-Brasil. "
            "A NFS-e só aceita e-CNPJ ou e-CPF emitidos por autoridade da ICP-Brasil."
        )
    return c


def conferir_para_emitente(cert: Certificado, cnpj_ou_cpf_emitente: str, mei: bool = False) -> list[str]:
    """Avisa quando o certificado pode não servir para o emitente (regra E0718).

    Devolve lista de avisos; vazia quando o vínculo é direto. Não impede o uso:
    procuração e representante legal só o governo confere.
    """
    avisos = []
    emit = limpa_cnpj(cnpj_ou_cpf_emitente)
    if cert.vencido():
        avisos.append(f"O certificado venceu em {cert.valido_ate:%d/%m/%Y}. É preciso renovar para emitir.")
    if cert.tipo == "PJ":
        if len(emit) == 14 and cert.documento[:8] != emit[:8]:
            avisos.append(
                "O CNPJ do certificado é de outra empresa. A nota só será aceita se houver procuração "
                "cadastrada no Portal de Serviços da Receita Federal."
            )
        if len(emit) == 11:
            avisos.append("Certificado de empresa assinando por pessoa física: exige procuração cadastrada na Receita.")
    elif cert.tipo == "PF" and len(emit) == 14:
        if mei:
            avisos.append(
                "Certificado de pessoa física: é aceito quando o CPF é o do titular do MEI "
                "(o governo confere no cadastro do Simples Nacional)."
            )
        else:
            avisos.append(
                "Certificado de pessoa física: é aceito quando o CPF é o do responsável legal da empresa "
                "no CNPJ, ou quando há procuração cadastrada na Receita."
            )
    elif cert.tipo == "PF" and len(emit) == 11 and cert.documento != emit:
        avisos.append("O CPF do certificado é diferente do CPF do emitente: exige procuração cadastrada na Receita.")
    return avisos


# --- Conexão ------------------------------------------------------------------

def contexto_padrao() -> ssl.SSLContext:
    """Contexto que confere a identidade do servidor.

    No Windows as autoridades vêm do sistema. Onde o Python não acha nenhuma
    (alguns aparelhos Android), usa a lista do pacote certifi, se instalado.
    """
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get("x509_ca"):
        try:
            import certifi

            ctx.load_verify_locations(certifi.where())
        except ImportError:
            pass
    return ctx


def contexto_tls(cert: Certificado) -> ssl.SSLContext:
    """Contexto de conexão que apresenta o certificado do cliente ao governo.

    A biblioteca padrão só carrega chave a partir de arquivo. O arquivo é
    temporário, cifrado com uma senha sorteada que só existe na memória, e é
    apagado logo depois de carregado.
    """
    ctx = contexto_padrao()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    senha = secrets.token_urlsafe(32).encode("ascii")
    pem = cert.cert.public_bytes(serialization.Encoding.PEM)
    for extra in cert.cadeia:
        pem += extra.public_bytes(serialization.Encoding.PEM)
    pem += cert.chave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(senha),
    )
    fd, caminho = tempfile.mkstemp(prefix="nd_", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        ctx.load_cert_chain(caminho, password=senha)
    finally:
        try:
            tam = os.path.getsize(caminho)
            with open(caminho, "r+b") as f:
                f.write(b"\0" * tam)
        except OSError:
            pass
        try:
            os.remove(caminho)
        except OSError:
            pass
    return ctx


# --- Guarda protegida (DPAPI do Windows) ---------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(dados: bytes, proteger: bool) -> bytes:
    if sys.platform != "win32":
        raise CertificadoErro("A guarda protegida do certificado só existe no Windows.")
    entrada = _Blob(len(dados), ctypes.cast(ctypes.create_string_buffer(dados, len(dados)), ctypes.POINTER(ctypes.c_char)))
    saida = _Blob()
    crypt32 = ctypes.windll.crypt32
    func = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    ok = func(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(saida))
    if not ok:
        raise CertificadoErro(
            "O Windows não liberou o certificado guardado. Isso acontece quando ele foi salvo por outro "
            "usuário ou em outro computador. Cadastre o certificado de novo."
        )
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


# No Windows a proteção é a DPAPI. Em outro sistema, quem hospeda o programa
# informa o seu cofre (no Android, a chave do Android Keystore; ver ponte.py).
_cofre: tuple | None = None


def usar_cofre(proteger_fn, desproteger_fn) -> None:
    """Troca a proteção do certificado guardado. Cada função recebe e devolve bytes."""
    global _cofre
    _cofre = (proteger_fn, desproteger_fn)


def proteger(dados: bytes) -> bytes:
    if _cofre is not None:
        return _cofre[0](dados)
    return _dpapi(dados, True)


def desproteger(dados: bytes) -> bytes:
    if _cofre is not None:
        try:
            return _cofre[1](dados)
        except Exception as e:
            raise CertificadoErro(
                "O aparelho não liberou o certificado guardado. Cadastre o certificado de novo."
            ) from e
    return _dpapi(dados, False)


def _arq_cert() -> Path:
    return marca.pasta_dados() / "certificado.bin"


def _arq_senha() -> Path:
    return marca.pasta_dados() / "senha.bin"


def guardar(dados_pfx: bytes, senha: str) -> Certificado:
    """Confere e guarda o certificado e a senha, cifrados para o usuário do Windows."""
    cert = carregar_pfx(dados_pfx, senha)
    _arq_cert().write_bytes(proteger(dados_pfx))
    _arq_senha().write_bytes(proteger((senha or "").encode("utf-8")))
    return cert


def ha_guardado() -> bool:
    return _arq_cert().exists() and _arq_senha().exists()


def abrir_guardado() -> Certificado:
    if not ha_guardado():
        raise CertificadoErro("Nenhum certificado cadastrado. Cadastre o certificado digital para emitir.")
    pfx = desproteger(_arq_cert().read_bytes())
    senha = desproteger(_arq_senha().read_bytes()).decode("utf-8")
    return carregar_pfx(pfx, senha)


def remover_guardado() -> None:
    for arq in (_arq_cert(), _arq_senha()):
        try:
            arq.unlink()
        except FileNotFoundError:
            pass
