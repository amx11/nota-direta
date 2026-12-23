"""Página "Notas": tudo o que foi emitido, com PDF, XML, cancelamento e conferência."""
from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import banco as B, eventos
from ..documentos import formata_moeda
from ..emissao import Emissor, Resultado, dicas_para
from . import estilo
from .componentes import (
    Ocupado,
    aviso,
    botao,
    cabecalho,
    combo,
    com_rotulo,
    em_segundo_plano,
    fileira,
    informar,
    muda_aviso,
    perguntar,
    rotulo,
    texto_longo,
)

COR_SITUACAO = {
    B.AUTORIZADA: estilo.CERTO,
    B.REJEITADA: estilo.ERRO,
    B.INCERTA: estilo.ATENCAO,
    B.ENVIANDO: estilo.ATENCAO,
    B.CANCELADA: estilo.TINTA_FRACA,
    B.RASCUNHO: estilo.TINTA_FRACA,
}


def _data_br(texto: str) -> str:
    return f"{texto[8:10]}/{texto[5:7]}/{texto[:4]}" if len(texto) >= 10 else ""


class DialogoCancelar(QDialog):
    def __init__(self, pai, numero: str):
        super().__init__(pai)
        self.setWindowTitle("Cancelar nota")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        v.addWidget(texto_longo(
            f"O cancelamento da nota nº {numero} é registrado no governo e não pode ser desfeito. "
            "A prefeitura define o prazo em que o cancelamento é aceito; fora dele, o governo recusa o pedido."
        ))
        self.motivo = combo()
        for cod, nome in eventos.MOTIVOS_CANCELAMENTO.items():
            self.motivo.addItem(nome, cod)
        v.addWidget(com_rotulo("Motivo", self.motivo))
        self.texto = QPlainTextEdit()
        self.texto.setPlaceholderText("Explique em uma frase (mínimo de 15 letras)")
        self.texto.setFixedHeight(72)
        v.addWidget(com_rotulo("Explicação", self.texto))
        self.erro = aviso("", "erro")
        v.addWidget(self.erro)
        v.addLayout(fileira(None, botao("Não cancelar", self.reject), botao("Cancelar a nota", self._aceita, "perigo")))

    def _aceita(self) -> None:
        if len(" ".join(self.texto.toPlainText().split())) < 15:
            muda_aviso(self.erro, "Explique o motivo com pelo menos 15 letras.", "erro")
            return
        self.accept()


class PaginaNotas(QWidget):
    mudou = Signal()
    editar = Signal(object, object)   # (Nota, id do registro ou None para cópia)

    COLUNAS = ["Data", "Número", "Cliente", "Serviço", "Valor", "Situação"]

    def __init__(self, emissor: Emissor):
        super().__init__()
        self.setObjectName("pagina")
        self.emissor = emissor
        self.banco = emissor.banco
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        self.resumo = rotulo("", "fraco")
        v.addLayout(fileira((cabecalho("Notas", "Tudo o que saiu deste programa, do mais recente para o mais antigo."), 1), self.resumo))
        self.busca = QLineEdit()
        self.busca.setPlaceholderText("Procurar por cliente, CPF/CNPJ, descrição ou número")
        self.busca.setClearButtonEnabled(True)
        v.addWidget(self.busca)

        self.tabela = QTableWidget(0, len(self.COLUNAS))
        self.tabela.setHorizontalHeaderLabels(self.COLUNAS)
        self.tabela.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabela.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tabela.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabela.verticalHeader().hide()
        self.tabela.setShowGrid(False)
        self.tabela.setAlternatingRowColors(False)
        cab = self.tabela.horizontalHeader()
        cab.setHighlightSections(False)
        cab.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        cab.setSectionResizeMode(QHeaderView.ResizeToContents)
        cab.setSectionResizeMode(2, QHeaderView.Stretch)
        cab.setSectionResizeMode(3, QHeaderView.Stretch)
        v.addWidget(self.tabela, 1)
        self.vazio = texto_longo("Nenhuma nota por aqui ainda. Emita a primeira em \"Nova nota\".")
        v.addWidget(self.vazio)

        self.detalhe = aviso("", "neutro")
        v.addWidget(self.detalhe)
        self.b_pdf = botao("Abrir PDF", self.abrir_pdf, "principal")
        self.b_xml = botao("Salvar XML em...", self.salvar_xml)
        self.b_copiar = botao("Usar como modelo", self.copiar)
        self.b_corrigir = botao("Corrigir e enviar", self.corrigir, "principal")
        self.b_conferir = botao("Conferir com o governo", self.conferir, "principal")
        self.b_cancelar = botao("Cancelar nota", self.cancelar, "perigo")
        self.b_apagar = botao("Apagar", self.apagar, "perigo")
        v.addLayout(fileira(self.b_pdf, self.b_corrigir, self.b_conferir, self.b_xml, self.b_copiar, None, self.b_apagar, self.b_cancelar))
        self.ocupado = Ocupado(self)

        self.busca.textChanged.connect(lambda _t: self.atualizar())
        self.tabela.itemSelectionChanged.connect(self._selecionou)
        self.tabela.itemDoubleClicked.connect(lambda _i: self._duplo())
        self.atualizar()

    # --- lista ------------------------------------------------------------------------
    def atualizar(self) -> None:
        ambiente = self.banco.ambiente()
        marcado = self._id()
        notas = self.banco.notas(ambiente, self.busca.text())
        self.tabela.setRowCount(len(notas))
        for i, n in enumerate(notas):
            textos = [
                _data_br(n["competencia"] or n["criada_em"]),
                n["numero_nfse"] or "-",
                n["cliente_nome"] or "Consumidor não identificado",
                " ".join(n["descricao"].split())[:80],
                formata_moeda(Decimal(n["valor"] or "0")),
                B.NOME_SITUACAO.get(n["situacao"], n["situacao"]),
            ]
            for j, texto in enumerate(textos):
                item = QTableWidgetItem(texto)
                item.setData(Qt.UserRole, n["id"])
                if j == 4:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if j == 5:
                    item.setForeground(QColor(COR_SITUACAO.get(n["situacao"], estilo.TINTA)))
                self.tabela.setItem(i, j, item)
            if n["id"] == marcado:
                self.tabela.selectRow(i)
        self.vazio.setVisible(not notas)
        self.tabela.setVisible(bool(notas))
        hoje = dt.date.today()
        teste = "  (ambiente de teste)" if ambiente != "1" else ""
        self.resumo.setText(f"Emitido neste mês: {formata_moeda(self.banco.total_do_mes(ambiente, hoje.year, hoje.month))}{teste}")
        self._selecionou()

    def _id(self) -> int | None:
        itens = self.tabela.selectedItems()
        return itens[0].data(Qt.UserRole) if itens else None

    def _registro(self) -> dict | None:
        ident = self._id()
        return self.banco.nota(ident) if ident is not None else None

    def _selecionou(self) -> None:
        reg = self._registro()
        s = reg["situacao"] if reg else ""
        self.b_pdf.setVisible(s in (B.AUTORIZADA, B.CANCELADA))
        self.b_xml.setVisible(s in (B.AUTORIZADA, B.CANCELADA))
        self.b_cancelar.setVisible(s == B.AUTORIZADA)
        self.b_corrigir.setVisible(s in (B.REJEITADA, B.RASCUNHO))
        self.b_conferir.setVisible(s in (B.INCERTA, B.ENVIANDO))
        self.b_apagar.setVisible(s in (B.REJEITADA, B.RASCUNHO))
        self.b_copiar.setVisible(bool(reg))
        if not reg:
            muda_aviso(self.detalhe, "", "neutro")
        elif s == B.REJEITADA:
            motivos = (reg["mensagens"] or "não informado").split("\n")
            dicas = dicas_para(motivos)
            muda_aviso(
                self.detalhe,
                "Recusada pelo governo. Motivo:\n" + "\n".join(motivos) + ("\nO que fazer: " + " ".join(dicas) if dicas else ""), "erro",
            )
        elif s in (B.INCERTA, B.ENVIANDO):
            muda_aviso(self.detalhe, "Enviada sem resposta. Clique em \"Conferir com o governo\": o programa descobre se ela foi gerada e não emite em dobro.", "atencao")
        elif s == B.CANCELADA:
            muda_aviso(self.detalhe, reg["mensagens"] or "Nota cancelada.", "neutro")
        elif s == B.AUTORIZADA:
            muda_aviso(self.detalhe, f"Chave de acesso: {reg['chave']}" + (f"\nAvisos do governo: {reg['mensagens']}" if reg["mensagens"] else ""), "neutro")
        else:
            muda_aviso(self.detalhe, "Rascunho: ainda não foi enviada ao governo.", "neutro")

    def _duplo(self) -> None:
        reg = self._registro()
        if not reg:
            return
        if reg["situacao"] in (B.AUTORIZADA, B.CANCELADA):
            self.abrir_pdf()
        elif reg["situacao"] in (B.REJEITADA, B.RASCUNHO):
            self.corrigir()

    # --- ações --------------------------------------------------------------------------
    def abrir_pdf(self) -> None:
        ident = self._id()
        if ident is None:
            return
        try:
            caminho = self.emissor.exportar_pdf(ident)
        except (OSError, ValueError) as e:
            informar(self, "Não foi possível gerar o PDF", "Feche o PDF se ele estiver aberto e tente de novo.", str(e), erro=True)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(caminho)))

    def salvar_xml(self) -> None:
        reg = self._registro()
        if not reg:
            return
        sugestao = os.path.join(str(self.banco.ler("ultima_pasta", os.path.expanduser("~/Documents"))), self.emissor.nome_base(reg) + ".xml")
        caminho, _ = QFileDialog.getSaveFileName(self, "Salvar o XML da nota", sugestao, "XML (*.xml)")
        if not caminho:
            return
        destino = Path(caminho)
        self.banco.gravar("ultima_pasta", str(destino.parent))
        try:
            destino.write_bytes(bytes(reg["xml_nfse"]))
        except OSError as e:
            informar(self, "Não foi possível salvar", "O arquivo não pôde ser gravado nessa pasta.", str(e), erro=True)

    def copiar(self) -> None:
        reg = self._registro()
        if not reg:
            return
        nota = B.nota_de_texto(reg["dados"])
        nota.numero = 0
        nota.competencia = dt.date.today()
        nota.emissao = None
        nota.substitui = None
        self.editar.emit(nota, None)

    def corrigir(self) -> None:
        reg = self._registro()
        if reg:
            self.editar.emit(B.nota_de_texto(reg["dados"]), reg["id"])

    def apagar(self) -> None:
        ident = self._id()
        if ident is None:
            return
        if perguntar(self, "Apagar", "Apagar esta nota que não chegou a ser emitida?", "Apagar", "Manter"):
            self.banco.apagar_nota(ident)
            self.atualizar()
            self.mudou.emit()

    def conferir(self) -> None:
        ident = self._id()
        if ident is None:
            return
        self.ocupado.mostrar("Perguntando ao governo se a nota foi gerada")
        em_segundo_plano(self, lambda: self.emissor.resolver(ident), self._voltou, self._falhou)

    def cancelar(self) -> None:
        reg = self._registro()
        if not reg:
            return
        d = DialogoCancelar(self, reg["numero_nfse"])
        if d.exec() != QDialog.Accepted:
            return
        ident, motivo, texto = reg["id"], d.motivo.currentData(), d.texto.toPlainText()
        self.ocupado.mostrar("Registrando o cancelamento no governo")
        em_segundo_plano(self, lambda: self.emissor.cancelar(ident, motivo, texto), self._voltou, self._falhou)

    def _voltou(self, r: Resultado) -> None:
        self.ocupado.esconder()
        self.atualizar()
        self.mudou.emit()
        if not r.ok:
            informar(self, "Não concluído", r.texto or "A operação não foi concluída.", "\n".join(r.mensagens), erro=True)
        elif r.texto:
            informar(self, "Pronto", r.texto)

    def _falhou(self, erro: str) -> None:
        self.ocupado.esconder()
        self.atualizar()
        informar(self, "Algo deu errado", "O programa encontrou um erro que não esperava. Tente de novo em instantes.", erro, erro=True)
