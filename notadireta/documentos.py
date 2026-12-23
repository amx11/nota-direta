"""CPF, CNPJ, CEP, telefone e valores em dinheiro: validar, limpar e formatar."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTAVO = Decimal("0.01")


def so_digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


def limpa_cnpj(texto: str | None) -> str:
    """CNPJ sem pontuação. Mantém letras: o CNPJ alfanumérico vale desde julho de 2026."""
    return re.sub(r"[^0-9A-Za-z]", "", texto or "").upper()


# --- CPF -------------------------------------------------------------------

def valida_cpf(cpf: str | None) -> bool:
    c = so_digitos(cpf)
    if len(c) != 11 or c == c[0] * 11:
        return False
    for n in (9, 10):
        soma = sum(int(c[i]) * (n + 1 - i) for i in range(n))
        dv = (soma * 10) % 11 % 10
        if dv != int(c[n]):
            return False
    return True


def formata_cpf(cpf: str | None) -> str:
    c = so_digitos(cpf)
    if len(c) != 11:
        return cpf or ""
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"


# --- CNPJ (numérico e alfanumérico) ----------------------------------------

def _valor_caractere(ch: str) -> int:
    # Regra da Receita para o CNPJ alfanumérico: valor = código ASCII - 48
    # ('0'..'9' = 0..9, 'A' = 17, 'B' = 18 ...).
    return ord(ch) - 48


def _dv_cnpj(base: str) -> int:
    pesos = list(range(2, 10))
    soma = 0
    for i, ch in enumerate(reversed(base)):
        soma += _valor_caractere(ch) * pesos[i % 8]
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def valida_cnpj(cnpj: str | None) -> bool:
    c = limpa_cnpj(cnpj)
    if len(c) != 14 or not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", c):
        return False
    if c == c[0] * 14:
        return False
    d1 = _dv_cnpj(c[:12])
    d2 = _dv_cnpj(c[:12] + str(d1))
    return c[12:] == f"{d1}{d2}"


def formata_cnpj(cnpj: str | None) -> str:
    c = limpa_cnpj(cnpj)
    if len(c) != 14:
        return cnpj or ""
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def tipo_documento(doc: str | None) -> str:
    """'CPF', 'CNPJ' ou '' conforme o que foi digitado e passou na validação."""
    if valida_cpf(doc) and len(so_digitos(doc)) == 11 and len(limpa_cnpj(doc)) == 11:
        return "CPF"
    if valida_cnpj(doc):
        return "CNPJ"
    return ""


def limpa_documento(doc: str | None) -> str:
    t = tipo_documento(doc)
    if t == "CPF":
        return so_digitos(doc)
    if t == "CNPJ":
        return limpa_cnpj(doc)
    return ""


def formata_documento(doc: str | None) -> str:
    t = tipo_documento(doc)
    if t == "CPF":
        return formata_cpf(doc)
    if t == "CNPJ":
        return formata_cnpj(doc)
    return doc or ""


# --- CEP e telefone --------------------------------------------------------

def valida_cep(cep: str | None) -> bool:
    return len(so_digitos(cep)) == 8


def formata_cep(cep: str | None) -> str:
    c = so_digitos(cep)
    return f"{c[:5]}-{c[5:]}" if len(c) == 8 else (cep or "")


def formata_telefone(fone: str | None) -> str:
    f = so_digitos(fone)
    if len(f) == 11:
        return f"({f[:2]}) {f[2:7]}-{f[7:]}"
    if len(f) == 10:
        return f"({f[:2]}) {f[2:6]}-{f[6:]}"
    return fone or ""


def valida_email(email: str | None) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", (email or "").strip()))


# --- Dinheiro --------------------------------------------------------------

def decimal_br(texto) -> Decimal | None:
    """Lê '1.234,56', '1234,56', '1234.56' ou 'R$ 50' e devolve Decimal com 2 casas.

    Devolve None quando o texto não é um valor.
    """
    if isinstance(texto, Decimal):
        return texto.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    if isinstance(texto, (int, float)):
        return Decimal(str(texto)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    t = (texto or "").strip().replace("R$", "").replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return Decimal(t).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def arredonda(valor: Decimal) -> Decimal:
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def valor_xml(valor: Decimal) -> str:
    """Formato dos campos de valor da DPS (tipo TSDec15V2): ponto e duas casas."""
    return f"{arredonda(valor):.2f}"


def formata_moeda(valor: Decimal | None) -> str:
    if valor is None:
        return ""
    v = arredonda(valor)
    inteiro, _, cent = f"{abs(v):.2f}".partition(".")
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    sinal = "-" if v < 0 else ""
    return f"{sinal}R$ {'.'.join(grupos)},{cent}"


def formata_percentual(valor: Decimal | None) -> str:
    if valor is None:
        return ""
    return f"{valor:.2f}".replace(".", ",") + " %"
