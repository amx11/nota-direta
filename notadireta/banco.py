"""Banco de dados local (SQLite): empresa, clientes, serviços e notas.

Fica em pasta_dados()/notadireta.db. Datas em ISO 8601; valores em texto
decimal com ponto ("150.00"). Os XML enviados e recebidos ficam guardados na
própria nota, que é o comprovante fiscal do usuário.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import json
import sqlite3
import threading
from decimal import Decimal
from pathlib import Path

from . import marca
from .documentos import limpa_documento
from .dps import Emitente, Endereco, Evento, Nota, Obra, Servico, Substituicao, Tomador, Tributacao

RASCUNHO = "rascunho"
ENVIANDO = "enviando"      # numerada e assinada, ainda sem resposta
INCERTA = "incerta"        # enviada sem resposta: consultar antes de reenviar
AUTORIZADA = "autorizada"
REJEITADA = "rejeitada"
CANCELADA = "cancelada"

NOME_SITUACAO = {
    RASCUNHO: "Rascunho",
    ENVIANDO: "Enviando",
    INCERTA: "Sem resposta do governo",
    AUTORIZADA: "Emitida",
    REJEITADA: "Recusada",
    CANCELADA: "Cancelada",
}

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY,
    documento TEXT NOT NULL DEFAULT '',
    nome TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    fone TEXT NOT NULL DEFAULT '',
    inscricao_municipal TEXT NOT NULL DEFAULT '',
    cep TEXT NOT NULL DEFAULT '',
    logradouro TEXT NOT NULL DEFAULT '',
    numero TEXT NOT NULL DEFAULT '',
    complemento TEXT NOT NULL DEFAULT '',
    bairro TEXT NOT NULL DEFAULT '',
    municipio TEXT NOT NULL DEFAULT '',
    usado_em TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS clientes_doc ON clientes(documento);
CREATE TABLE IF NOT EXISTS servicos (
    id INTEGER PRIMARY KEY,
    apelido TEXT NOT NULL,
    codigo TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    nbs TEXT NOT NULL DEFAULT '',
    valor TEXT NOT NULL DEFAULT '',
    ind_op TEXT NOT NULL DEFAULT '',
    cst TEXT NOT NULL DEFAULT '000',
    cclass TEXT NOT NULL DEFAULT '000001',
    ativ_sn TEXT NOT NULL DEFAULT '',
    codigo_municipal TEXT NOT NULL DEFAULT '',
    usado_em TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS notas (
    id INTEGER PRIMARY KEY,
    ambiente TEXT NOT NULL,
    serie TEXT NOT NULL,
    numero INTEGER NOT NULL,
    id_dps TEXT NOT NULL DEFAULT '',
    situacao TEXT NOT NULL,
    chave TEXT NOT NULL DEFAULT '',
    numero_nfse TEXT NOT NULL DEFAULT '',
    competencia TEXT NOT NULL DEFAULT '',
    emitida_em TEXT NOT NULL DEFAULT '',
    valor TEXT NOT NULL DEFAULT '0.00',
    cliente_documento TEXT NOT NULL DEFAULT '',
    cliente_nome TEXT NOT NULL DEFAULT '',
    servico_codigo TEXT NOT NULL DEFAULT '',
    descricao TEXT NOT NULL DEFAULT '',
    dados TEXT NOT NULL DEFAULT '{}',
    xml_dps BLOB,
    xml_nfse BLOB,
    xml_evento BLOB,
    mensagens TEXT NOT NULL DEFAULT '',
    criada_em TEXT NOT NULL,
    atualizada_em TEXT NOT NULL,
    UNIQUE (ambiente, serie, numero)
);
CREATE INDEX IF NOT EXISTS notas_data ON notas(emitida_em);
"""


# --- Nota <-> JSON -------------------------------------------------------------

def _para_json(valor):
    if isinstance(valor, Decimal):
        return {"$dec": str(valor)}
    if isinstance(valor, dt.datetime):
        return {"$dh": valor.isoformat()}
    if isinstance(valor, dt.date):
        return {"$data": valor.isoformat()}
    if dataclasses.is_dataclass(valor) and not isinstance(valor, type):
        return {f.name: _para_json(getattr(valor, f.name)) for f in dataclasses.fields(valor)}
    return valor


def _de_json(valor):
    if isinstance(valor, dict):
        if "$dec" in valor:
            return Decimal(valor["$dec"])
        if "$dh" in valor:
            return dt.datetime.fromisoformat(valor["$dh"])
        if "$data" in valor:
            return dt.date.fromisoformat(valor["$data"])
        return {k: _de_json(v) for k, v in valor.items()}
    return valor


def _monta(classe, dado: dict | None):
    """Cria o objeto ignorando chaves que a versão atual não conhece."""
    if dado is None:
        return None
    nomes = {f.name for f in dataclasses.fields(classe)}
    return classe(**{k: v for k, v in dado.items() if k in nomes})


def nota_para_texto(nota: Nota) -> str:
    return json.dumps(_para_json(nota), ensure_ascii=False)


def nota_de_texto(texto: str) -> Nota:
    d = _de_json(json.loads(texto or "{}"))
    if not d:
        return Nota()
    em = dict(d.get("emitente") or {})
    em["endereco"] = _monta(Endereco, em.get("endereco")) or Endereco()
    to = dict(d.get("tomador") or {})
    to["endereco"] = _monta(Endereco, to.get("endereco")) or Endereco()
    sv = dict(d.get("servico") or {})
    if sv.get("obra"):
        o = dict(sv["obra"])
        o["endereco"] = _monta(Endereco, o.get("endereco")) or Endereco()
        sv["obra"] = _monta(Obra, o)
    if sv.get("evento"):
        e = dict(sv["evento"])
        e["endereco"] = _monta(Endereco, e.get("endereco")) or Endereco()
        sv["evento"] = _monta(Evento, e)
    return Nota(
        emitente=_monta(Emitente, em),
        tomador=_monta(Tomador, to),
        servico=_monta(Servico, sv),
        trib=_monta(Tributacao, d.get("trib") or {}),
        valor=d.get("valor") or Decimal("0"),
        numero=d.get("numero") or 0,
        competencia=d.get("competencia"),
        emissao=d.get("emissao"),
        ambiente=d.get("ambiente") or "2",
        substitui=_monta(Substituicao, d.get("substitui")),
    )


def _agora() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def _uma_de_cada_vez(classe):
    """A emissão roda fora da linha de execução da tela e usa o mesmo banco:
    cada operação pública espera a anterior terminar."""
    for nome, funcao in list(vars(classe).items()):
        if nome.startswith("_") or not callable(funcao) or isinstance(funcao, staticmethod):
            continue

        def embrulha(f):
            @functools.wraps(f)
            def protegida(self, *a, **k):
                with self._trava:
                    return f(self, *a, **k)
            return protegida

        setattr(classe, nome, embrulha(funcao))
    return classe


@_uma_de_cada_vez
class Banco:
    def __init__(self, caminho: str | Path | None = None):
        self._trava = threading.RLock()
        self.caminho = Path(caminho) if caminho else marca.pasta_dados() / "notadireta.db"
        self.con = sqlite3.connect(str(self.caminho), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.executescript(_ESQUEMA)
        self.con.commit()

    def fechar(self) -> None:
        self.con.close()

    # --- configuração -----------------------------------------------------------
    def ler(self, chave: str, padrao=None):
        linha = self.con.execute("SELECT valor FROM config WHERE chave = ?", (chave,)).fetchone()
        if linha is None:
            return padrao
        try:
            return _de_json(json.loads(linha["valor"]))
        except json.JSONDecodeError:
            return padrao

    def gravar(self, chave: str, valor) -> None:
        self.con.execute(
            "INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (chave, json.dumps(_para_json(valor), ensure_ascii=False)),
        )
        self.con.commit()

    def emitente(self) -> Emitente | None:
        d = self.ler("emitente")
        if not d:
            return None
        d = dict(d)
        d["endereco"] = _monta(Endereco, d.get("endereco")) or Endereco()
        return _monta(Emitente, d)

    def gravar_emitente(self, em: Emitente) -> None:
        self.gravar("emitente", em)

    def ambiente(self) -> str:
        return str(self.ler("ambiente", "2"))

    # --- clientes ----------------------------------------------------------------
    def salvar_cliente(self, t: Tomador, ident: int | None = None) -> int:
        """Grava o cliente. Sem `ident`, atualiza o que tiver o mesmo CPF/CNPJ."""
        # O documento é guardado sem pontuação, para o mesmo cliente não entrar duas vezes.
        documento = limpa_documento(t.documento) or t.documento.strip()
        t = dataclasses.replace(t, documento=documento)
        campos = (
            t.documento, t.nome, t.email, t.fone, t.inscricao_municipal, t.endereco.cep, t.endereco.logradouro,
            t.endereco.numero, t.endereco.complemento, t.endereco.bairro, t.endereco.municipio, _agora(),
        )
        if ident is None and t.documento:
            achado = self.con.execute("SELECT id FROM clientes WHERE documento = ?", (t.documento,)).fetchone()
            ident = achado["id"] if achado else None
        if ident is None:
            cur = self.con.execute(
                "INSERT INTO clientes (documento, nome, email, fone, inscricao_municipal, cep, logradouro, numero,"
                " complemento, bairro, municipio, usado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", campos,
            )
            ident = cur.lastrowid
        else:
            self.con.execute(
                "UPDATE clientes SET documento=?, nome=?, email=?, fone=?, inscricao_municipal=?, cep=?, logradouro=?,"
                " numero=?, complemento=?, bairro=?, municipio=?, usado_em=? WHERE id=?", campos + (ident,),
            )
        self.con.commit()
        return ident

    @staticmethod
    def _tomador(l: sqlite3.Row) -> Tomador:
        return Tomador(
            documento=l["documento"], nome=l["nome"], email=l["email"], fone=l["fone"],
            inscricao_municipal=l["inscricao_municipal"],
            endereco=Endereco(l["cep"], l["logradouro"], l["numero"], l["complemento"], l["bairro"], l["municipio"]),
        )

    def clientes(self, busca: str = "") -> list[tuple[int, Tomador]]:
        b = f"%{busca.strip()}%"
        linhas = self.con.execute(
            "SELECT * FROM clientes WHERE nome LIKE ? OR documento LIKE ? ORDER BY usado_em DESC, nome", (b, b),
        ).fetchall()
        return [(l["id"], self._tomador(l)) for l in linhas]

    def cliente(self, ident: int) -> Tomador | None:
        l = self.con.execute("SELECT * FROM clientes WHERE id = ?", (ident,)).fetchone()
        return self._tomador(l) if l else None

    def apagar_cliente(self, ident: int) -> None:
        self.con.execute("DELETE FROM clientes WHERE id = ?", (ident,))
        self.con.commit()

    # --- serviços ------------------------------------------------------------------
    def salvar_servico(self, s: dict, ident: int | None = None) -> int:
        """`s` com as chaves: apelido, codigo, descricao, nbs, valor, ind_op, cst, cclass, ativ_sn, codigo_municipal."""
        nomes = ("apelido", "codigo", "descricao", "nbs", "valor", "ind_op", "cst", "cclass", "ativ_sn", "codigo_municipal")
        padroes = {"cst": "000", "cclass": "000001"}
        valores = tuple(str(s.get(n) or padroes.get(n, "")) for n in nomes) + (_agora(),)
        if ident is None:
            cur = self.con.execute(
                f"INSERT INTO servicos ({', '.join(nomes)}, usado_em) VALUES ({', '.join('?' * (len(nomes) + 1))})", valores,
            )
            ident = cur.lastrowid
        else:
            self.con.execute(
                f"UPDATE servicos SET {', '.join(n + '=?' for n in nomes)}, usado_em=? WHERE id=?", valores + (ident,),
            )
        self.con.commit()
        return ident

    def servicos(self) -> list[dict]:
        return [dict(l) for l in self.con.execute("SELECT * FROM servicos ORDER BY usado_em DESC, apelido")]

    def servico(self, ident: int) -> dict | None:
        l = self.con.execute("SELECT * FROM servicos WHERE id = ?", (ident,)).fetchone()
        return dict(l) if l else None

    def apagar_servico(self, ident: int) -> None:
        self.con.execute("DELETE FROM servicos WHERE id = ?", (ident,))
        self.con.commit()

    # --- notas ---------------------------------------------------------------------
    def proximo_numero(self, ambiente: str, serie: str) -> int:
        """Próximo número de DPS da série: maior já usado + 1, ou o número inicial
        configurado (para quem já emitiu por outro programa com a mesma série)."""
        maior = self.con.execute(
            "SELECT COALESCE(MAX(numero), 0) AS n FROM notas WHERE ambiente = ? AND serie = ?", (ambiente, str(int(serie))),
        ).fetchone()["n"]
        inicial = int(self.ler(f"numero_inicial_{ambiente}", 1) or 1)
        return max(maior + 1, inicial)

    def salvar_nota(self, nota: Nota, situacao: str, ident: int | None = None, **extras) -> int:
        """Grava a nota. `extras`: id_dps, chave, numero_nfse, xml_dps, xml_nfse, xml_evento, mensagens."""
        agora = _agora()
        base = {
            "ambiente": nota.ambiente,
            "serie": str(int(nota.emitente.serie or "1")),
            "numero": nota.numero,
            "situacao": situacao,
            "competencia": nota.competencia.isoformat() if nota.competencia else "",
            "emitida_em": nota.emissao.isoformat() if nota.emissao else "",
            "valor": f"{nota.valor:.2f}",
            "cliente_documento": nota.tomador.documento,
            "cliente_nome": nota.tomador.nome,
            "servico_codigo": nota.servico.codigo,
            "descricao": nota.servico.descricao,
            "dados": nota_para_texto(nota),
            "atualizada_em": agora,
        }
        base.update(extras)
        if ident is None:
            base["criada_em"] = agora
            nomes = list(base)
            cur = self.con.execute(
                f"INSERT INTO notas ({', '.join(nomes)}) VALUES ({', '.join('?' * len(nomes))})", [base[n] for n in nomes],
            )
            ident = cur.lastrowid
        else:
            nomes = list(base)
            self.con.execute(
                f"UPDATE notas SET {', '.join(n + '=?' for n in nomes)} WHERE id=?", [base[n] for n in nomes] + [ident],
            )
        self.con.commit()
        return ident

    def atualizar_nota(self, ident: int, **campos) -> None:
        campos["atualizada_em"] = _agora()
        nomes = list(campos)
        self.con.execute(f"UPDATE notas SET {', '.join(n + '=?' for n in nomes)} WHERE id=?", [campos[n] for n in nomes] + [ident])
        self.con.commit()

    def nota(self, ident: int) -> dict | None:
        l = self.con.execute("SELECT * FROM notas WHERE id = ?", (ident,)).fetchone()
        return dict(l) if l else None

    def notas(self, ambiente: str | None = None, busca: str = "", limite: int = 500) -> list[dict]:
        """Lista para a tela (sem os XML), mais recentes primeiro."""
        colunas = (
            "id, ambiente, serie, numero, id_dps, situacao, chave, numero_nfse, competencia, emitida_em, valor,"
            " cliente_documento, cliente_nome, servico_codigo, descricao, mensagens, criada_em, atualizada_em"
        )
        sql = f"SELECT {colunas} FROM notas WHERE 1=1"
        args: list = []
        if ambiente:
            sql += " AND ambiente = ?"
            args.append(ambiente)
        if busca.strip():
            sql += " AND (cliente_nome LIKE ? OR cliente_documento LIKE ? OR descricao LIKE ? OR numero_nfse LIKE ?)"
            args += [f"%{busca.strip()}%"] * 4
        sql += " ORDER BY criada_em DESC, id DESC LIMIT ?"
        args.append(limite)
        return [dict(l) for l in self.con.execute(sql, args)]

    def apagar_nota(self, ident: int) -> bool:
        """Só apaga o que nunca chegou a existir no governo (rascunho ou recusada)."""
        l = self.con.execute("SELECT situacao FROM notas WHERE id = ?", (ident,)).fetchone()
        if not l or l["situacao"] not in (RASCUNHO, REJEITADA):
            return False
        self.con.execute("DELETE FROM notas WHERE id = ?", (ident,))
        self.con.commit()
        return True

    def total_do_mes(self, ambiente: str, ano: int, mes: int) -> Decimal:
        """Soma das notas emitidas (não canceladas) com competência no mês."""
        prefixo = f"{ano:04d}-{mes:02d}"
        linhas = self.con.execute(
            "SELECT valor FROM notas WHERE ambiente = ? AND situacao = ? AND competencia LIKE ?",
            (ambiente, AUTORIZADA, prefixo + "%"),
        ).fetchall()
        return sum((Decimal(l["valor"]) for l in linhas), Decimal("0"))

    def total_do_ano(self, ambiente: str, ano: int) -> Decimal:
        linhas = self.con.execute(
            "SELECT valor FROM notas WHERE ambiente = ? AND situacao = ? AND competencia LIKE ?",
            (ambiente, AUTORIZADA, f"{ano:04d}-%"),
        ).fetchall()
        return sum((Decimal(l["valor"]) for l in linhas), Decimal("0"))
