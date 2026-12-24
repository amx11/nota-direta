"""Consultas que poupam digitação: endereço pelo CEP e empresa pelo CNPJ.

Usam serviços públicos gratuitos, sem cadastro nem chave:
  - ViaCEP (viacep.com.br): endereço e código IBGE do município a partir do CEP;
  - BrasilAPI (brasilapi.com.br): dados do CNPJ no cadastro da Receita Federal.

São conveniência. Se o serviço estiver fora do ar, a função devolve None e o
usuário preenche à mão; nada na emissão depende delas.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import marca
from .certificado import contexto_padrao
from .documentos import limpa_cnpj, so_digitos, valida_cnpj
from .dps import Endereco

ESPERA = 8.0
# Desligado nos testes para não depender de internet nem expor dados.
INTERNET = True


@dataclass
class EmpresaConsultada:
    nome: str = ""
    fantasia: str = ""
    endereco: Endereco | None = None
    fone: str = ""
    email: str = ""
    mei: bool | None = None       # None = o cadastro não informou
    simples: bool | None = None
    situacao: str = ""
    tributacao: str = ""          # "REAL" ou "PRESUMIDO", pela última declaração à Receita; "" = sem informação
    tributacao_ano: int | None = None


def _tributacao(lista) -> tuple[str, int | None]:
    """Forma de tributação do lucro na declaração mais recente que consta no cadastro público.

    O cadastro traz uma linha por ano declarado (LUCRO REAL, LUCRO PRESUMIDO, LUCRO ARBITRADO,
    IMUNE, ISENTA...). Vale a do ano mais recente; se ela não for real nem presumido, não há sugestão.
    """
    validas = [i for i in (lista if isinstance(lista, list) else []) if isinstance(i, dict) and isinstance(i.get("ano"), int)]
    if not validas:
        return "", None
    ultima = max(validas, key=lambda i: i["ano"])
    forma = str(ultima.get("forma_de_tributacao") or "").upper()
    return ("REAL" if "LUCRO REAL" in forma else "PRESUMIDO" if "LUCRO PRESUMIDO" in forma else ""), ultima["ano"]


def regime_sugerido(e: EmpresaConsultada) -> tuple[str, str]:
    """Regime a deixar marcado em Minha empresa e de onde veio a informação.

    Devolve ("MEI" | "SIMPLES" | "NORMAL" | "REAL" | "", texto). MEI e Simples vêm do cadastro atual
    do CNPJ. Lucro real ou presumido vêm da última declaração, que é de ano anterior: a empresa pode
    ter trocado depois, por isso é sugestão para a pessoa conferir.
    """
    if e.mei:
        return "MEI", "O cadastro do CNPJ indica MEI."
    if e.simples:
        return "SIMPLES", "O cadastro do CNPJ indica Simples Nacional."
    if e.tributacao == "REAL":
        return "REAL", f"A declaração de {e.tributacao_ano} à Receita foi pelo Lucro Real. Confira se continua assim neste ano."
    if e.tributacao == "PRESUMIDO":
        return "NORMAL", f"A declaração de {e.tributacao_ano} à Receita foi pelo Lucro Presumido. Confira se continua assim neste ano."
    if e.mei is False and e.simples is False:
        return "NORMAL", "O cadastro indica empresa fora do Simples, sem dizer se é Lucro Presumido ou Lucro Real. Confira o regime."
    return "", ""


def _json(url: str) -> dict | None:
    if not INTERNET:
        return None
    pedido = urllib.request.Request(url, headers={"User-Agent": f"{marca.PASTA}/{marca.VERSAO}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=ESPERA, context=contexto_padrao()) as r:
            dado = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return dado if isinstance(dado, dict) else None


def endereco_do_cep(cep: str) -> Endereco | None:
    """Rua, bairro e município do CEP. None quando o CEP não existe ou não houve resposta."""
    c = so_digitos(cep)
    if len(c) != 8:
        return None
    d = _json(f"https://viacep.com.br/ws/{c}/json/")
    if not d or d.get("erro"):
        return None
    return Endereco(
        cep=c,
        logradouro=str(d.get("logradouro") or ""),
        complemento="",
        bairro=str(d.get("bairro") or ""),
        municipio=so_digitos(str(d.get("ibge") or ""))[:7],
    )


def empresa_do_cnpj(cnpj: str) -> EmpresaConsultada | None:
    """Dados públicos do CNPJ. None quando não encontrado ou sem resposta."""
    c = limpa_cnpj(cnpj)
    if not valida_cnpj(c):
        return None
    d = _json(f"https://brasilapi.com.br/api/cnpj/v1/{c}")
    if not d or not d.get("razao_social"):
        return None
    rua = " ".join(p for p in (str(d.get("descricao_tipo_de_logradouro") or ""), str(d.get("logradouro") or "")) if p).strip()
    fone = so_digitos(str(d.get("ddd_telefone_1") or ""))
    return EmpresaConsultada(
        nome=str(d.get("razao_social") or ""),
        fantasia=str(d.get("nome_fantasia") or ""),
        endereco=Endereco(
            cep=so_digitos(str(d.get("cep") or "")),
            logradouro=rua,
            numero=str(d.get("numero") or ""),
            complemento=str(d.get("complemento") or ""),
            bairro=str(d.get("bairro") or ""),
            municipio=so_digitos(str(d.get("codigo_municipio_ibge") or ""))[:7],
        ),
        fone=fone,
        email=str(d.get("email") or "").lower(),
        mei=d.get("opcao_pelo_mei") if isinstance(d.get("opcao_pelo_mei"), bool) else None,
        simples=d.get("opcao_pelo_simples") if isinstance(d.get("opcao_pelo_simples"), bool) else None,
        situacao=str(d.get("descricao_situacao_cadastral") or ""),
        tributacao=_tributacao(d.get("regime_tributario"))[0],
        tributacao_ano=_tributacao(d.get("regime_tributario"))[1],
    )
