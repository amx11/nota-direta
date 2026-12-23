"""Verifica se o governo publicou documentos técnicos novos da NFS-e.

Uso: python ferramentas/atualizar_oficial.py [--baixar] [--marcar]

Compara a lista do Portal da NFS-e (Biblioteca > Documentação técnica) com a
lista já vista (docs/oficial/CONHECIDOS.txt) e mostra o que apareceu depois.
Com --baixar, grava os novos em docs/oficial/novos para conferência; com
--marcar, registra a lista de hoje como vista. Nada no programa muda sozinho.

Quando sair esquema XSD novo: conferir o que mudou, substituir os arquivos em
notadireta/dados/xsd, rodar ferramentas/gerar_dados.py se as planilhas
mudaram e rodar os testes.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
OFICIAL = RAIZ / "docs" / "oficial"
CONHECIDOS = OFICIAL / "CONHECIDOS.txt"
BASE = "https://www.gov.br/nfse/++api++/pt-br/biblioteca/documentacao-tecnica"
PASTAS = ("documentacao-atual", "producao-restrita", "rtc")
# Só o que afeta o programa: esquemas, leiautes e regras, tabelas e notas técnicas.
INTERESSA = ("esquema", "xsd", "anexo", "nt-0", "nota-tecnica", "manual-contribuintes")


def _json(url: str) -> dict:
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(pedido, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def publicados() -> list[tuple[str, str, str]]:
    """(pasta, nome do arquivo, endereço para baixar) dos documentos de interesse."""
    saida = []
    for pasta in PASTAS:
        dado = _json(f"{BASE}/{pasta}?b_size=300")
        for item in dado.get("items", []):
            if item.get("@type") != "File":
                continue
            endereco = item["@id"]
            nome = endereco.rsplit("/", 1)[-1]
            if any(chave in nome.lower() for chave in INTERESSA):
                saida.append((pasta, nome, endereco + "/@@download/file"))
    return saida


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    baixar = "--baixar" in sys.argv
    lista = publicados()
    if "--marcar" in sys.argv:
        CONHECIDOS.write_text("\n".join(sorted(f"{pasta}/{nome}" for pasta, nome, _ in lista)) + "\n", encoding="utf-8")
        print(f"{len(lista)} documentos registrados como já vistos em {CONHECIDOS.name}.")
        return 0
    vistos = set(CONHECIDOS.read_text(encoding="utf-8").split()) if CONHECIDOS.exists() else set()
    novos = [(pasta, nome, url) for pasta, nome, url in lista if f"{pasta}/{nome}" not in vistos]
    if not novos:
        print("Nada novo no portal desde a última conferência.")
        return 0
    print(f"{len(novos)} documento(s) publicados depois da última conferência:")
    destino = OFICIAL / "novos"
    for pasta, nome, url in sorted(novos):
        print(f"  [{pasta}] {nome}")
        if baixar:
            destino.mkdir(exist_ok=True)
            pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(pedido, timeout=120) as r:
                (destino / nome).write_bytes(r.read())
    if baixar:
        print(f"Gravados em {destino}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
