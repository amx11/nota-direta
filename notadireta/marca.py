"""Nome, versão e pasta de dados do programa. Só aqui o nome aparece escrito."""
from __future__ import annotations

import os
from pathlib import Path

NOME = "Nota Direta"
VERSAO = "0.3.7"
# Vai no campo verAplic da DPS (máximo de 20 caracteres no esquema).
VER_APLIC = f"NotaDireta_{VERSAO}"[:20]
PASTA = "NotaDireta"
# Endereço do serviço de emissão por procuração (notadireta/servidor). Vazio enquanto
# o serviço não estiver no ar: a opção de emitir sem certificado fica indisponível.
SERVIDOR_PROCURACAO = ""
# Onde o aplicativo pergunta qual é a versão mais recente (ver notadireta/atualizacao.py).
ENDERECO_VERSAO = "https://nfdireta.com/versao.json"


def pasta_dados() -> Path:
    """Pasta onde ficam o banco, o certificado protegido e as notas emitidas.

    NOTADIRETA_DADOS troca o local (usado pelos testes para não tocar nos dados reais).
    """
    base = os.environ.get("NOTADIRETA_DADOS")
    if base:
        p = Path(base)
    else:
        raiz = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(raiz) / PASTA
    p.mkdir(parents=True, exist_ok=True)
    return p
