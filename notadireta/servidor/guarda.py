"""Banco do serviço de procuração: contas, aparelhos vinculados, códigos de
ativação e o registro de tudo o que foi assinado em nome de cada conta."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import sqlite3
import threading
from pathlib import Path

from ..documentos import limpa_documento, tipo_documento

ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # sem 0/O e 1/I, que se confundem ao digitar
TENTATIVAS = 5                                  # códigos errados seguidos antes de travar
TRAVA = dt.timedelta(hours=1)
ATIVA, BLOQUEADA = "ativa", "bloqueada"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS contas (
    cnpj TEXT PRIMARY KEY, nome TEXT NOT NULL, situacao TEXT NOT NULL DEFAULT 'ativa',
    criada_em TEXT NOT NULL, limite_dia INTEGER NOT NULL DEFAULT 200,
    falhas INTEGER NOT NULL DEFAULT 0, travada_ate TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS codigos (cnpj TEXT PRIMARY KEY, resumo TEXT NOT NULL, vence_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS aparelhos (
    resumo TEXT PRIMARY KEY, cnpj TEXT NOT NULL, nome TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL, visto_em TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS registro (
    id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT NOT NULL, cnpj TEXT NOT NULL, acao TEXT NOT NULL,
    ambiente TEXT NOT NULL DEFAULT '', alvo TEXT NOT NULL DEFAULT '', resultado TEXT NOT NULL,
    detalhe TEXT NOT NULL DEFAULT '', resumo_xml TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS registro_cnpj ON registro (cnpj, quando);
"""


class GuardaErro(Exception):
    """`motivo`: 'codigo' (não confere ou venceu), 'travada' ou 'cadastro'."""

    def __init__(self, motivo: str, texto: str):
        super().__init__(texto)
        self.motivo = motivo


def _agora() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _resumo(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def normaliza_codigo(codigo: str) -> str:
    return "".join(c for c in (codigo or "").upper() if c.isalnum())


def cnpj_limpo(cnpj: str) -> str:
    if tipo_documento(cnpj or "") != "CNPJ":
        raise GuardaErro("cadastro", "CNPJ inválido.")
    return limpa_documento(cnpj)


class Guarda:
    def __init__(self, caminho: str | Path = ":memory:"):
        self._trava = threading.RLock()
        self.con = sqlite3.connect(str(caminho), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with self._trava:
            self.con.executescript(ESQUEMA)
            self.con.commit()

    def fechar(self) -> None:
        with self._trava:
            self.con.close()

    def _um(self, sql: str, *args) -> dict | None:
        with self._trava:
            linha = self.con.execute(sql, args).fetchone()
        return dict(linha) if linha else None

    def _faz(self, sql: str, *args) -> None:
        with self._trava:
            self.con.execute(sql, args)
            self.con.commit()

    # --- contas -------------------------------------------------------------------
    def nova_conta(self, cnpj: str, nome: str, limite_dia: int = 200) -> str:
        cnpj = cnpj_limpo(cnpj)
        nome = " ".join((nome or "").split())
        if not nome:
            raise GuardaErro("cadastro", "Informe o nome da empresa.")
        if self.conta(cnpj):
            raise GuardaErro("cadastro", "Já existe conta para este CNPJ.")
        self._faz("INSERT INTO contas (cnpj, nome, criada_em, limite_dia) VALUES (?, ?, ?, ?)", cnpj, nome, _agora().isoformat(), int(limite_dia))
        return cnpj

    def conta(self, cnpj: str) -> dict | None:
        return self._um("SELECT * FROM contas WHERE cnpj = ?", limpa_documento(cnpj or ""))

    def contas(self) -> list[dict]:
        with self._trava:
            return [dict(l) for l in self.con.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM aparelhos a WHERE a.cnpj = c.cnpj) AS aparelhos FROM contas c ORDER BY c.nome")]

    def definir_situacao(self, cnpj: str, situacao: str) -> None:
        if situacao not in (ATIVA, BLOQUEADA) or not self.conta(cnpj):
            raise GuardaErro("cadastro", "Conta não encontrada.")
        self._faz("UPDATE contas SET situacao = ? WHERE cnpj = ?", situacao, limpa_documento(cnpj))

    # --- códigos de ativação e aparelhos ----------------------------------------------
    def novo_codigo(self, cnpj: str, dias: int = 7, codigo: str | None = None) -> str:
        """Cria o código que o cliente digita no aplicativo. Vale uma vez; o anterior deixa de valer."""
        conta = self.conta(cnpj)
        if not conta:
            raise GuardaErro("cadastro", "Conta não encontrada.")
        codigo = normaliza_codigo(codigo) if codigo else "".join(secrets.choice(ALFABETO) for _ in range(10))
        vence = (_agora() + dt.timedelta(days=dias)).isoformat()
        self._faz("INSERT INTO codigos (cnpj, resumo, vence_em) VALUES (?, ?, ?) ON CONFLICT(cnpj) DO UPDATE SET resumo = excluded.resumo, vence_em = excluded.vence_em",
                  conta["cnpj"], _resumo(codigo), vence)
        self._faz("UPDATE contas SET falhas = 0, travada_ate = '' WHERE cnpj = ?", conta["cnpj"])
        return f"{codigo[:5]}-{codigo[5:]}" if len(codigo) == 10 else codigo

    def ativar(self, cnpj: str, codigo: str, aparelho: str = "") -> str:
        """Troca o código de ativação pela chave do aparelho. A resposta a código errado
        é a mesma para conta inexistente, para não revelar quem é cliente."""
        erro = GuardaErro("codigo", "O código de ativação não confere com este CNPJ, ou já venceu.")
        with self._trava:
            conta = self.conta(cnpj)
            if not conta:
                raise erro
            agora = _agora()
            if conta["travada_ate"] and agora < dt.datetime.fromisoformat(conta["travada_ate"]):
                raise GuardaErro("travada", "Muitas tentativas com código errado. Aguarde uma hora ou peça um código novo.")
            linha = self._um("SELECT * FROM codigos WHERE cnpj = ?", conta["cnpj"])
            certo = bool(linha) and hmac.compare_digest(linha["resumo"], _resumo(normaliza_codigo(codigo))) \
                and agora < dt.datetime.fromisoformat(linha["vence_em"])
            if not certo:
                falhas = conta["falhas"] + 1
                trava = (agora + TRAVA).isoformat() if falhas >= TENTATIVAS else ""
                self._faz("UPDATE contas SET falhas = ?, travada_ate = ? WHERE cnpj = ?", 0 if trava else falhas, trava, conta["cnpj"])
                raise erro
            chave = secrets.token_urlsafe(32)
            self.con.execute("DELETE FROM codigos WHERE cnpj = ?", (conta["cnpj"],))
            self.con.execute("UPDATE contas SET falhas = 0, travada_ate = '' WHERE cnpj = ?", (conta["cnpj"],))
            self.con.execute("INSERT INTO aparelhos (resumo, cnpj, nome, criado_em) VALUES (?, ?, ?, ?)",
                             (_resumo(chave), conta["cnpj"], " ".join((aparelho or "").split())[:60], agora.isoformat()))
            self.con.commit()
            return chave

    def conta_da_chave(self, chave: str) -> dict | None:
        """Conta do aparelho que apresentou esta chave (só o resumo dela fica guardado)."""
        if not chave:
            return None
        ap = self._um("SELECT * FROM aparelhos WHERE resumo = ?", _resumo(chave))
        if not ap:
            return None
        self._faz("UPDATE aparelhos SET visto_em = ? WHERE resumo = ?", _agora().isoformat(), ap["resumo"])
        return self.conta(ap["cnpj"])

    def desligar(self, chave: str) -> None:
        self._faz("DELETE FROM aparelhos WHERE resumo = ?", _resumo(chave))

    def desligar_aparelhos(self, cnpj: str) -> None:
        self._faz("DELETE FROM aparelhos WHERE cnpj = ?", limpa_documento(cnpj))

    # --- registro ---------------------------------------------------------------------
    def registrar(self, cnpj: str, acao: str, ambiente: str, alvo: str, resultado: str, detalhe: str = "", resumo_xml: str = "") -> None:
        self._faz("INSERT INTO registro (quando, cnpj, acao, ambiente, alvo, resultado, detalhe, resumo_xml) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                  _agora().isoformat(), cnpj, acao, ambiente, alvo, resultado, detalhe[:500], resumo_xml)

    def enviadas_hoje(self, cnpj: str) -> int:
        """Notas desta conta que chegaram ao governo hoje (contam para o limite diário)."""
        inicio = _agora().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        linha = self._um("SELECT COUNT(*) AS n FROM registro WHERE cnpj = ? AND acao = 'emitir' AND resultado != 'recusada_aqui' AND quando >= ?", cnpj, inicio)
        return int(linha["n"])

    def registros(self, cnpj: str | None = None, limite: int = 50) -> list[dict]:
        with self._trava:
            if cnpj:
                cur = self.con.execute("SELECT * FROM registro WHERE cnpj = ? ORDER BY id DESC LIMIT ?", (limpa_documento(cnpj), limite))
            else:
                cur = self.con.execute("SELECT * FROM registro ORDER BY id DESC LIMIT ?", (limite,))
            return [dict(l) for l in cur]
