"""Comandos do serviço de procuração.

  python -m notadireta.servidor iniciar --pfx empresa.pfx [--porta 8444] [--endereco 127.0.0.1]
  python -m notadireta.servidor conta nova 11.222.333/0001-81 "Nome do cliente"
  python -m notadireta.servidor conta codigo 11.222.333/0001-81
  python -m notadireta.servidor conta bloquear|liberar|desligar 11.222.333/0001-81
  python -m notadireta.servidor contas
  python -m notadireta.servidor registro [CNPJ]

A senha do certificado vem da variável de ambiente NOTADIRETA_PFX_SENHA (nunca
da linha de comando, que fica no histórico). A pasta do banco é
NOTADIRETA_SERVIDOR_DADOS; sem ela, usa a pasta de dados do programa.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .. import marca
from ..certificado import CertificadoErro, carregar_pfx
from ..documentos import formata_documento
from .guarda import ATIVA, BLOQUEADA, Guarda, GuardaErro


def pasta() -> Path:
    p = Path(os.environ.get("NOTADIRETA_SERVIDOR_DADOS") or (marca.pasta_dados() / "servidor"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def principal(argumentos: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m notadireta.servidor", description="Serviço de emissão por procuração")
    sub = ap.add_subparsers(dest="comando", required=True)
    ini = sub.add_parser("iniciar", help="liga o serviço")
    ini.add_argument("--pfx", default=os.environ.get("NOTADIRETA_PFX"), help="certificado A1 da empresa procuradora")
    ini.add_argument("--endereco", default="127.0.0.1")
    ini.add_argument("--porta", type=int, default=8444)
    ini.add_argument("--tls-cert")
    ini.add_argument("--tls-chave")
    ini.add_argument("--so-testes", action="store_true", help="atende só o ambiente de testes do governo")
    conta = sub.add_parser("conta", help="cria e administra contas")
    conta.add_argument("acao", choices=["nova", "codigo", "bloquear", "liberar", "desligar"])
    conta.add_argument("cnpj")
    conta.add_argument("nome", nargs="?", default="")
    sub.add_parser("contas", help="lista as contas")
    reg = sub.add_parser("registro", help="últimos pedidos atendidos")
    reg.add_argument("cnpj", nargs="?")
    a = ap.parse_args(argumentos)
    guarda = Guarda(pasta() / "servidor.db")
    try:
        if a.comando == "iniciar":
            return _iniciar(a, guarda)
        if a.comando == "conta":
            if a.acao == "nova":
                guarda.nova_conta(a.cnpj, a.nome)
            if a.acao in ("nova", "codigo"):
                print("Código de ativação (vale 7 dias, uma vez):", guarda.novo_codigo(a.cnpj))
            elif a.acao in ("bloquear", "liberar"):
                guarda.definir_situacao(a.cnpj, BLOQUEADA if a.acao == "bloquear" else ATIVA)
                print("Conta", "bloqueada." if a.acao == "bloquear" else "liberada.")
            elif a.acao == "desligar":
                guarda.desligar_aparelhos(a.cnpj)
                print("Aparelhos desvinculados. Para vincular de novo, gere um código.")
        elif a.comando == "contas":
            for c in guarda.contas():
                print(f"{formata_documento(c['cnpj'])}  {c['situacao']:<9}  {c['aparelhos']} aparelho(s)  {c['nome']}")
        elif a.comando == "registro":
            for r in reversed(guarda.registros(a.cnpj)):
                print(f"{r['quando'][:19]}  {formata_documento(r['cnpj'])}  {r['acao']:<11} {r['resultado']:<13} {r['alvo']} {r['detalhe']}")
    except GuardaErro as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        guarda.fechar() if a.comando != "iniciar" else None
    return 0


def _iniciar(a, guarda: Guarda) -> int:
    from .. import sefin
    from .porta import servir
    from .servico import Servico

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not a.pfx:
        print("Informe o certificado da procuradora: --pfx arquivo.pfx (ou a variável NOTADIRETA_PFX).", file=sys.stderr)
        return 2
    try:
        cert = carregar_pfx(a.pfx, os.environ.get("NOTADIRETA_PFX_SENHA", ""))
    except CertificadoErro as e:
        print(f"Certificado: {e} A senha vem da variável NOTADIRETA_PFX_SENHA.", file=sys.stderr)
        return 2
    if cert.vencido():
        print("O certificado da procuradora está vencido.", file=sys.stderr)
        return 2
    if a.endereco not in ("127.0.0.1", "localhost") and not a.tls_cert:
        print("Aviso: endereço público sem TLS aqui. Só use assim atrás de um proxy HTTPS.", file=sys.stderr)
    ambientes = (sefin.HOMOLOGACAO,) if a.so_testes else (sefin.PRODUCAO, sefin.HOMOLOGACAO)
    servidor = servir(Servico(guarda, cert, ambientes=ambientes), a.endereco, a.porta, a.tls_cert, a.tls_chave)
    print(f"Serviço de procuração no ar em {a.endereco}:{a.porta}. Procuradora: {cert.titular} ({formata_documento(cert.documento)}).")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()
        guarda.fechar()
    return 0


if __name__ == "__main__":
    sys.exit(principal())
