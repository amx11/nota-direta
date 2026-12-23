"""Janela principal: menu lateral e as páginas."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import banco as B, marca
from ..emissao import Emissor
from . import estilo
from .componentes import esperar_tarefas, fileira
from .pagina_cadastros import PaginaClientes, PaginaServicos
from .pagina_empresa import PaginaEmpresa
from .pagina_nota import PaginaNota
from .pagina_notas import PaginaNotas

LARGURA_MINIMA, ALTURA_MINIMA = 1000, 640
ICONE = Path(__file__).resolve().parent.parent / "dados" / "icone.ico"


class Janela(QMainWindow):
    def __init__(self, emissor: Emissor | None = None):
        super().__init__()
        self.emissor = emissor or Emissor(B.Banco())
        self.banco = self.emissor.banco
        self.setWindowTitle(marca.NOME)
        if ICONE.exists():
            self.setWindowIcon(QIcon(str(ICONE)))
        self.setMinimumSize(LARGURA_MINIMA, ALTURA_MINIMA)
        self.resize(1180, 760)

        centro = QWidget()
        self.setCentralWidget(centro)
        h = fileira(espaco=0)
        centro.setLayout(h)

        # Menu lateral
        lateral = QWidget()
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(estilo.LARGURA_LATERAL)
        lateral.setAttribute(Qt.WA_StyledBackground, True)
        vl = QVBoxLayout(lateral)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        m = QLabel(marca.NOME)
        m.setObjectName("marca")
        vl.addWidget(m)
        s = QLabel("NFS-e direto no governo")
        s.setObjectName("submarca")
        s.setWordWrap(True)
        vl.addWidget(s)
        self.pilha = QStackedWidget()
        self.grupo = QButtonGroup(self)
        self.grupo.setExclusive(True)

        self.p_nota = PaginaNota(self.emissor)
        self.p_notas = PaginaNotas(self.emissor)
        self.p_clientes = PaginaClientes(self.banco)
        self.p_servicos = PaginaServicos(self.banco)
        self.p_empresa = PaginaEmpresa(self.emissor)
        for i, (texto, pagina) in enumerate((
            ("Nova nota", self.p_nota), ("Notas", self.p_notas), ("Clientes", self.p_clientes),
            ("Meus serviços", self.p_servicos), ("Minha empresa", self.p_empresa),
        )):
            b = QPushButton(texto)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.grupo.addButton(b, i)
            vl.addWidget(b)
            self.pilha.addWidget(pagina)
        vl.addStretch(1)
        self.rodape = QLabel("")
        self.rodape.setObjectName("rodape")
        self.rodape.setWordWrap(True)
        vl.addWidget(self.rodape)
        h.addWidget(lateral)
        h.addWidget(self.pilha, 1)

        self.grupo.idClicked.connect(self.ir)
        self.p_nota.emitiu.connect(self._algo_mudou)
        self.p_nota.pedir_empresa.connect(lambda: self.ir(4))
        self.p_notas.mudou.connect(self._algo_mudou)
        self.p_notas.editar.connect(self._editar)
        self.p_clientes.mudou.connect(self.p_nota.atualizar_listas)
        self.p_servicos.mudou.connect(self.p_nota.atualizar_listas)
        self.p_empresa.mudou.connect(self._config_mudou)
        self._config_mudou()
        # Primeira vez: começa pela configuração da empresa
        self.ir(0 if self.banco.emitente() else 4)

    def ir(self, indice: int) -> None:
        self.pilha.setCurrentIndex(indice)
        b = self.grupo.button(indice)
        if b is not None:
            b.setChecked(True)
        if indice == 1:
            self.p_notas.atualizar()
        elif indice == 2:
            self.p_clientes.atualizar()
        elif indice == 3:
            self.p_servicos.atualizar()

    def _algo_mudou(self) -> None:
        self.p_notas.atualizar()
        self.p_nota.atualizar_listas()
        self.p_nota.agendar()

    def _config_mudou(self) -> None:
        self.p_nota.atualizar_configuracao()
        self.p_notas.atualizar()
        em = self.banco.emitente()
        teste = self.banco.ambiente() != "1"
        linhas = [em.nome if em and em.nome else "Empresa não configurada", "Ambiente de teste" if teste else "Produção", f"Versão {marca.VERSAO}"]
        self.rodape.setText("\n".join(linhas))

    def _editar(self, nota, ident) -> None:
        self.p_nota.carregar(nota, ident)
        self.ir(0)

    def closeEvent(self, evento) -> None:
        self.p_nota._relogio.stop()
        for pagina in (self.p_nota, self.p_notas, self.p_empresa, self.p_clientes):
            esperar_tarefas(pagina, 3000)
        self.banco.fechar()
        super().closeEvent(evento)


def cria_aplicacao(argumentos: list[str] | None = None) -> QApplication:
    app = QApplication.instance() or QApplication(argumentos if argumentos is not None else sys.argv)
    QLocale.setDefault(QLocale(QLocale.Portuguese, QLocale.Brazil))
    app.setApplicationName(marca.NOME)
    if sys.platform == "win32":
        # Sem isto a barra de tarefas agrupa a janela sob o ícone do Python.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{marca.PASTA}.{marca.VERSAO}")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(estilo.FOLHA)
    return app


def principal() -> int:
    app = cria_aplicacao()
    janela = Janela()
    janela.show()
    return app.exec()
