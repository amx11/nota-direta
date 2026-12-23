"""Peças reutilizadas pelas páginas: campos, cartões, avisos e tarefa em segundo plano."""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Callable

from PySide6.QtCore import QStringListModel, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import consultas, tabelas
from ..documentos import decimal_br, formata_cep, formata_moeda, so_digitos
from ..dps import Endereco
from . import estilo


def rotulo(texto: str, nome: str = "rotulo") -> QLabel:
    r = QLabel(texto)
    r.setObjectName(nome)
    return r


def texto_longo(texto: str, nome: str = "fraco") -> QLabel:
    r = QLabel(texto)
    r.setObjectName(nome)
    r.setWordWrap(True)
    return r


def aviso(texto: str = "", tipo: str = "neutro") -> QLabel:
    """Faixa de aviso. tipo: erro, atencao, certo ou neutro."""
    r = QLabel(texto)
    r.setObjectName(f"aviso_{tipo}")
    r.setWordWrap(True)
    r.setTextInteractionFlags(Qt.TextSelectableByMouse)
    r.setVisible(bool(texto))
    return r


def muda_aviso(etiqueta: QLabel, texto: str, tipo: str = "neutro") -> None:
    etiqueta.setObjectName(f"aviso_{tipo}")
    etiqueta.setText(texto)
    etiqueta.setVisible(bool(texto))
    etiqueta.style().unpolish(etiqueta)
    etiqueta.style().polish(etiqueta)


def linha() -> QFrame:
    f = QFrame()
    f.setObjectName("linha")
    return f


def cartao() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("cartao")
    v = QVBoxLayout(f)
    v.setContentsMargins(20, 16, 20, 20)
    v.setSpacing(estilo.ESPACO)
    return f, v


def com_rotulo(texto: str, campo: QWidget, dica: str = "") -> QWidget:
    """Campo com o nome em cima; a dica aparece ao parar o mouse."""
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)
    r = rotulo(texto)
    r.setBuddy(campo)
    v.addWidget(r)
    v.addWidget(campo)
    if dica:
        campo.setToolTip(dica)
        r.setToolTip(dica)
    return w


def botao(texto: str, ao_clicar: Callable | None = None, nome: str = "") -> QPushButton:
    b = QPushButton(texto)
    if nome:
        b.setObjectName(nome)
    b.setCursor(Qt.PointingHandCursor)
    if ao_clicar is not None:
        b.clicked.connect(lambda _=False: ao_clicar())
    return b


def combo(abrevia: bool = False) -> QComboBox:
    """Lista de escolha que encolhe com a janela em vez de impor a largura do maior item.

    `abrevia` é para listas de textos oficiais longos (NBS, classificação): o
    texto escolhido pode não caber, então fica inteiro na dica ao parar o mouse.
    """
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(8)
    c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    if abrevia:
        c.setProperty("abrevia", True)
        c.currentTextChanged.connect(c.setToolTip)
    return c


def marca_erro(campo: QWidget, erro: bool) -> None:
    if bool(campo.property("erro")) == erro:
        return
    campo.setProperty("erro", erro)
    campo.style().unpolish(campo)
    campo.style().polish(campo)


def perguntar(pai: QWidget, titulo: str, texto: str, sim: str = "Sim", nao: str = "Não") -> bool:
    caixa = QMessageBox(pai)
    caixa.setWindowTitle(titulo)
    caixa.setText(texto)
    caixa.setIcon(QMessageBox.Question)
    b_sim = caixa.addButton(sim, QMessageBox.AcceptRole)
    caixa.addButton(nao, QMessageBox.RejectRole)
    caixa.exec()
    return caixa.clickedButton() is b_sim


def informar(pai: QWidget, titulo: str, texto: str, detalhes: str = "", erro: bool = False) -> None:
    caixa = QMessageBox(pai)
    caixa.setWindowTitle(titulo)
    caixa.setText(texto)
    caixa.setIcon(QMessageBox.Warning if erro else QMessageBox.Information)
    if detalhes:
        caixa.setInformativeText(detalhes)
    caixa.addButton("Entendi", QMessageBox.AcceptRole)
    caixa.exec()


class CampoDinheiro(QLineEdit):
    """Valor em reais. Aceita '1500', '1.500,00' ou '1500,5'; formata ao sair do campo."""

    mudou = Signal()

    def __init__(self, grande: bool = False):
        super().__init__()
        if grande:
            self.setObjectName("dinheiro")
        self.setPlaceholderText("0,00")
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.editingFinished.connect(self._formata)
        self.textChanged.connect(lambda _t: self.mudou.emit())

    def valor(self) -> Decimal | None:
        return decimal_br(self.text())

    def definir(self, valor: Decimal | None) -> None:
        self.setText("" if valor is None else formata_moeda(valor).replace("R$ ", ""))

    def _formata(self) -> None:
        v = self.valor()
        if v is not None:
            self.definir(v)


class CampoPercentual(QLineEdit):
    mudou = Signal()

    def __init__(self):
        super().__init__()
        self.setPlaceholderText("0,00")
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.textChanged.connect(lambda _t: self.mudou.emit())

    def valor(self) -> Decimal | None:
        return decimal_br(self.text().replace("%", ""))

    def definir(self, valor: Decimal | None) -> None:
        self.setText("" if valor is None else f"{valor:.2f}".replace(".", ","))


class CampoMunicipio(QLineEdit):
    """Cidade com busca: digita o começo do nome e escolhe na lista."""

    mudou = Signal()

    def __init__(self):
        super().__init__()
        self._codigo = ""
        self.setPlaceholderText("Digite o nome da cidade")
        self._modelo = QStringListModel(self)
        self._completa = QCompleter(self._modelo, self)
        self._completa.setCaseSensitivity(Qt.CaseInsensitive)
        self._completa.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completa.setMaxVisibleItems(10)
        self.setCompleter(self._completa)
        self.textEdited.connect(self._procura)
        self._completa.activated[str].connect(self._escolheu)
        self.editingFinished.connect(self._confere)

    def _procura(self, texto: str) -> None:
        self._codigo = ""
        achados = tabelas.buscar_municipios(texto, 12) if len(texto.strip()) >= 2 else []
        self._modelo.setStringList([f"{m[1]} - {m[2]}" for m in achados])
        self.mudou.emit()

    def _escolheu(self, texto: str) -> None:
        self._fixa(texto)

    def _fixa(self, texto: str) -> None:
        nome, _, uf = texto.rpartition(" - ")
        m = tabelas.municipio_por_nome(nome, uf) if nome else None
        self._codigo = m[0] if m else ""
        self.mudou.emit()

    def _confere(self) -> None:
        if self._codigo:
            return
        texto = self.text().strip()
        if " - " in texto:
            self._fixa(texto)
        if not self._codigo and texto:
            achados = tabelas.buscar_municipios(texto, 2)
            if len(achados) == 1 or (achados and tabelas.sem_acento(achados[0][1]) == tabelas.sem_acento(texto)):
                self.definir(achados[0][0])

    def codigo(self) -> str:
        return self._codigo

    def definir(self, codigo: str) -> None:
        self._codigo = codigo if tabelas.municipio(codigo) else ""
        self.setText(tabelas.nome_municipio(self._codigo))
        self.mudou.emit()


class EditorEndereco(QWidget):
    """CEP, rua, número, complemento, bairro e cidade. O CEP preenche o resto."""

    mudou = Signal()

    def __init__(self):
        super().__init__()
        self.cep = QLineEdit()
        self.cep.setPlaceholderText("00000-000")
        self.cep.setMaxLength(9)
        self.rua = QLineEdit()
        self.numero = QLineEdit()
        self.complemento = QLineEdit()
        self.bairro = QLineEdit()
        self.cidade = CampoMunicipio()
        self.situacao = rotulo("", "fraco")
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(estilo.ESPACO)
        g.setVerticalSpacing(estilo.ESPACO)
        g.addWidget(com_rotulo("CEP", self.cep), 0, 0)
        g.addWidget(com_rotulo("Rua", self.rua), 0, 1, 1, 2)
        g.addWidget(com_rotulo("Número", self.numero), 0, 3)
        g.addWidget(com_rotulo("Complemento", self.complemento), 1, 0)
        g.addWidget(com_rotulo("Bairro", self.bairro), 1, 1)
        g.addWidget(com_rotulo("Cidade", self.cidade), 1, 2, 1, 2)
        g.addWidget(self.situacao, 2, 0, 1, 4)
        g.setColumnStretch(0, 2)
        g.setColumnStretch(1, 3)
        g.setColumnStretch(2, 3)
        g.setColumnStretch(3, 2)
        self._ultimo_cep = ""
        self._tarefas: list[Tarefa] = []
        self.cep.textEdited.connect(self._cep_mudou)
        self.cep.editingFinished.connect(lambda: self.cep.setText(formata_cep(self.cep.text())))
        for campo in (self.rua, self.numero, self.complemento, self.bairro):
            campo.textEdited.connect(lambda _t: self.mudou.emit())
        self.cidade.mudou.connect(self.mudou.emit)

    def _cep_mudou(self, texto: str) -> None:
        self.mudou.emit()
        c = so_digitos(texto)
        if len(c) != 8 or c == self._ultimo_cep:
            return
        self._ultimo_cep = c
        self.situacao.setText("Buscando o endereço do CEP...")
        em_segundo_plano(self, lambda: consultas.endereco_do_cep(c), self._chegou, lambda _e: self.situacao.setText(""))

    def _chegou(self, e: Endereco | None) -> None:
        if e is None or so_digitos(self.cep.text()) != e.cep:
            self.situacao.setText("" if e is not None else "CEP não encontrado na busca: preencha o endereço à mão.")
            return
        self.situacao.setText("")
        if e.logradouro and not self.rua.text().strip():
            self.rua.setText(e.logradouro)
        if e.bairro and not self.bairro.text().strip():
            self.bairro.setText(e.bairro)
        if e.municipio:
            self.cidade.definir(e.municipio)
        self.mudou.emit()
        if not self.numero.text().strip():
            self.numero.setFocus()

    def endereco(self) -> Endereco:
        return Endereco(
            cep=so_digitos(self.cep.text()), logradouro=self.rua.text().strip(), numero=self.numero.text().strip(),
            complemento=self.complemento.text().strip(), bairro=self.bairro.text().strip(), municipio=self.cidade.codigo(),
        )

    def definir(self, e: Endereco | None) -> None:
        e = e or Endereco()
        self._ultimo_cep = so_digitos(e.cep)
        self.cep.setText(formata_cep(e.cep) if e.cep else "")
        self.rua.setText(e.logradouro)
        self.numero.setText(e.numero)
        self.complemento.setText(e.complemento)
        self.bairro.setText(e.bairro)
        self.cidade.definir(e.municipio)
        self.situacao.setText("")


class Tarefa(QThread):
    """Roda uma função fora da tela, para a janela não travar."""

    pronto = Signal(object)
    falhou = Signal(str)

    def __init__(self, funcao: Callable, pai=None):
        super().__init__(pai)
        self._funcao = funcao

    def run(self) -> None:
        try:
            self.pronto.emit(self._funcao())
        except Exception as e:  # o erro volta para a tela, que explica ao usuário
            logging.getLogger("notadireta").exception("tarefa em segundo plano falhou")
            self.falhou.emit(f"{type(e).__name__}: {e}")


def em_segundo_plano(dono: QWidget, funcao: Callable, ao_terminar: Callable, ao_falhar: Callable | None = None) -> Tarefa:
    """Executa `funcao` em outra linha de execução e entrega o resultado na tela."""
    t = Tarefa(funcao, dono)
    guardadas = getattr(dono, "_tarefas", None)
    if guardadas is None:
        guardadas = []
        dono._tarefas = guardadas
    guardadas.append(t)

    def solta():
        if t in guardadas:
            guardadas.remove(t)
        t.deleteLater()

    t.pronto.connect(ao_terminar)
    if ao_falhar is not None:
        t.falhou.connect(ao_falhar)
    t.finished.connect(solta)
    t.start()
    return t


def esperar_tarefas(dono: QWidget, limite_ms: int = 5000) -> None:
    """Usado ao fechar e nos testes: aguarda o que ainda está rodando."""
    for t in list(getattr(dono, "_tarefas", [])):
        t.wait(limite_ms)


class Ocupado(QWidget):
    """Véu sobre a página com a mensagem do que está sendo feito."""

    def __init__(self, pai: QWidget):
        super().__init__(pai)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("background: rgba(244, 246, 245, 215);")
        v = QVBoxLayout(self)
        v.setAlignment(Qt.AlignCenter)
        self.texto = QLabel("")
        self.texto.setObjectName("secao")
        self.texto.setAlignment(Qt.AlignCenter)
        self.texto.setStyleSheet("background: transparent;")
        self.pontos = QLabel("")
        self.pontos.setObjectName("fraco")
        self.pontos.setAlignment(Qt.AlignCenter)
        self.pontos.setStyleSheet("background: transparent;")
        v.addWidget(self.texto)
        v.addWidget(self.pontos)
        self._n = 0
        self._relogio = QTimer(self)
        self._relogio.timeout.connect(self._anda)
        self.hide()
        pai.installEventFilter(self)

    def eventFilter(self, obj, evento):
        if obj is self.parent() and evento.type() == evento.Type.Resize:
            self.setGeometry(self.parent().rect())
        return False

    def _anda(self) -> None:
        self._n = (self._n + 1) % 4
        self.pontos.setText("Aguarde" + "." * self._n)

    def mostrar(self, texto: str) -> None:
        self.texto.setText(texto)
        self.pontos.setText("Aguarde")
        self.setGeometry(self.parent().rect())
        self.raise_()
        self.show()
        self._relogio.start(400)

    def esconder(self) -> None:
        self._relogio.stop()
        self.hide()


def cabecalho(titulo: str, subtitulo: str = "") -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(2)
    t = QLabel(titulo)
    t.setObjectName("titulo")
    v.addWidget(t)
    if subtitulo:
        s = QLabel(subtitulo)
        s.setObjectName("subtitulo")
        s.setWordWrap(True)
        v.addWidget(s)
    return w


def fileira(*itens, espaco: int = estilo.ESPACO) -> QHBoxLayout:
    """Linha de widgets; None vira espaço elástico e (widget, peso) estica o widget."""
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(espaco)
    for item in itens:
        if item is None:
            h.addStretch(1)
        elif isinstance(item, tuple):  # (widget, peso): ocupa a largura que sobrar
            h.addWidget(item[0], item[1])
        elif isinstance(item, QWidget):
            h.addWidget(item)
        else:
            h.addLayout(item)
    return h


def expansivel(w: QWidget) -> QWidget:
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return w
