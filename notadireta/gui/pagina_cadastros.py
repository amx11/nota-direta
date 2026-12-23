"""Clientes e serviços salvos, e a escolha do serviço na lista nacional."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import consultas, tabelas
from ..banco import Banco
from ..documentos import formata_documento, formata_moeda, decimal_br, tipo_documento, valida_email
from ..dps import Tomador
from ..emissao import sugestao_fiscal
from . import estilo
from .componentes import (
    CampoDinheiro,
    EditorEndereco,
    aviso,
    botao,
    cabecalho,
    combo,
    cartao,
    com_rotulo,
    em_segundo_plano,
    fileira,
    marca_erro,
    muda_aviso,
    perguntar,
    rotulo,
    texto_longo,
)


def descricao_indop(codigo: str) -> str:
    """Explica o indicador de operação em palavras do dia a dia."""
    info = tabelas.indops().get(codigo)
    if not info:
        return codigo
    onde = tabelas.sem_acento(info["incidencia"])
    if "estabelecimento do prestador" in onde:
        return "Feito no meu endereço (o cliente veio até mim)"
    if "local da presta" in onde:
        return "Feito em outro lugar (fui até o cliente ou ao local)"
    if "imovel" in onde:
        return "Serviço ligado a um imóvel"
    if "evento" in onde:
        return "Serviço ligado a um evento"
    if "destinat" in onde:
        return "Entregue a outra pessoa que não o cliente"
    return "Serviço em geral (imposto na cidade do cliente)"


class DialogoServico(QDialog):
    """Procura na lista nacional de serviços e devolve o código escolhido."""

    def __init__(self, pai=None, inicial: str = ""):
        super().__init__(pai)
        self.setWindowTitle("Escolher o serviço")
        self.setMinimumSize(640, 480)
        self.codigo = ""
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        v.addWidget(texto_longo(
            "Digite uma palavra do que você faz (por exemplo: cabelo, limpeza, aula, sistema). "
            "A lista é a nacional, a mesma usada pela prefeitura e pela Receita."
        ))
        self.busca = QLineEdit(inicial)
        self.busca.setPlaceholderText("Procurar serviço")
        self.busca.setClearButtonEnabled(True)
        v.addWidget(self.busca)
        self.lista = QListWidget()
        self.lista.setWordWrap(True)
        v.addWidget(self.lista, 1)
        self.b_ok = botao("Usar este serviço", self._aceita, "principal")
        self.b_ok.setEnabled(False)
        v.addLayout(fileira(None, botao("Cancelar", self.reject), self.b_ok))
        self.busca.textChanged.connect(self._procura)
        self.lista.currentItemChanged.connect(lambda atual, _a: self.b_ok.setEnabled(atual is not None))
        self.lista.itemDoubleClicked.connect(lambda _i: self._aceita())
        self._procura(inicial)

    def _procura(self, texto: str) -> None:
        self.lista.clear()
        achados = tabelas.buscar_servicos(texto, 60) if texto.strip() else tabelas.servicos()[:60]
        for cod, desc in achados:
            item = QListWidgetItem(f"{tabelas.formata_servico(cod)}   {desc}")
            item.setData(Qt.UserRole, cod)
            self.lista.addItem(item)
        if self.lista.count() == 1:
            self.lista.setCurrentRow(0)

    def _aceita(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            return
        self.codigo = item.data(Qt.UserRole)
        self.accept()


class DialogoServicoSalvo(QDialog):
    """Cria ou altera um serviço da lista "Meus serviços"."""

    def __init__(self, pai=None, dados: dict | None = None):
        super().__init__(pai)
        self.setWindowTitle("Serviço")
        self.setMinimumWidth(600)
        self.dados = dict(dados or {})
        self._codigo = self.dados.get("codigo", "")
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        self.apelido = QLineEdit(self.dados.get("apelido", ""))
        self.apelido.setPlaceholderText("Como você chama este serviço. Ex.: Corte de cabelo")
        v.addWidget(com_rotulo("Nome do serviço", self.apelido))
        self.rot_codigo = texto_longo("", "rotulo")
        v.addLayout(fileira(self.rot_codigo, None, botao("Escolher na lista nacional", self._escolhe)))
        self.descricao = QPlainTextEdit(self.dados.get("descricao", ""))
        self.descricao.setPlaceholderText("Texto que sai na nota. Pode ser ajustado em cada emissão.")
        self.descricao.setFixedHeight(72)
        v.addWidget(com_rotulo("Descrição que sai na nota", self.descricao))
        self.valor = CampoDinheiro()
        self.valor.definir(decimal_br(self.dados.get("valor", "")))
        self.onde = combo()
        v.addLayout(fileira(com_rotulo("Valor habitual (opcional)", self.valor), com_rotulo("Como é prestado", self.onde)))
        self.nbs = combo(abrevia=True)
        self.cclass = combo(abrevia=True)
        v.addWidget(com_rotulo(
            "Código NBS", self.nbs,
            "Nomenclatura Brasileira de Serviços: exigida na nota desde 01/10/2026. A lista traz os códigos que a tabela oficial liga a este serviço.",
        ))
        v.addWidget(com_rotulo(
            "Classificação do IBS/CBS", self.cclass,
            "Classificação tributária da reforma. A primeira opção é a tributação normal; as outras só valem em situações específicas da lei.",
        ))
        self.erro = aviso("", "erro")
        v.addWidget(self.erro)
        v.addLayout(fileira(None, botao("Cancelar", self.reject), botao("Salvar", self._salva, "principal")))
        self._mostra_codigo()

    def _escolhe(self) -> None:
        d = DialogoServico(self, self.apelido.text())
        if d.exec() == QDialog.Accepted:
            self._codigo = d.codigo
            for chave in ("nbs", "ind_op", "cclass", "cst", "ativ_sn"):
                self.dados.pop(chave, None)
            self._mostra_codigo()

    def _mostra_codigo(self) -> None:
        s = tabelas.servico(self._codigo)
        self.rot_codigo.setText(f"{tabelas.formata_servico(s[0])}  {s[1]}" if s else "Nenhum serviço escolhido na lista nacional.")
        sug = sugestao_fiscal(self._codigo) if s else {}
        self.nbs.clear()
        for cod, desc in tabelas.nbs_do_servico(self._codigo):
            self.nbs.addItem(f"{tabelas.formata_nbs(cod)}  {desc}", cod)
        self._seleciona(self.nbs, self.dados.get("nbs") or sug.get("nbs", ""))
        self.onde.clear()
        for cod in tabelas.indops_do_servico(self._codigo):
            if tabelas.indops().get(cod, {}).get("nfse"):
                self.onde.addItem(descricao_indop(cod), cod)
        self._seleciona(self.onde, self.dados.get("ind_op") or sug.get("ind_op", ""))
        self.cclass.clear()
        for cod, desc in tabelas.classificacoes_do_servico(self._codigo) or [("000001", "Situações tributadas integralmente pelo IBS e CBS.")]:
            self.cclass.addItem(f"{cod}  {desc}", cod)
        self._seleciona(self.cclass, self.dados.get("cclass") or sug.get("cclass", "000001"))

    @staticmethod
    def _seleciona(combo: QComboBox, valor: str) -> None:
        i = combo.findData(valor)
        combo.setCurrentIndex(i if i >= 0 else 0)

    def _salva(self) -> None:
        if not self.apelido.text().strip():
            muda_aviso(self.erro, "Dê um nome ao serviço.", "erro")
            return
        if not tabelas.servico(self._codigo):
            muda_aviso(self.erro, "Escolha o serviço na lista nacional.", "erro")
            return
        cclass = self.cclass.currentData() or "000001"
        valor = self.valor.valor()
        self.dados.update({
            "apelido": self.apelido.text().strip(),
            "codigo": self._codigo,
            "descricao": self.descricao.toPlainText().strip(),
            "valor": f"{valor:.2f}" if valor else "",
            "nbs": self.nbs.currentData() or "",
            "ind_op": self.onde.currentData() or "",
            "cclass": cclass,
            "cst": cclass[:3],
            "ativ_sn": sugestao_fiscal(self._codigo)["ativ_sn"],
        })
        self.accept()


class PaginaServicos(QWidget):
    mudou = Signal()

    def __init__(self, banco: Banco):
        super().__init__()
        self.setObjectName("pagina")
        self.banco = banco
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        v.addLayout(fileira((cabecalho("Meus serviços", "Cadastre uma vez o que você faz; na hora da nota é só escolher."), 1), botao("Novo serviço", self.novo, "principal"),
        ))
        self.lista = QListWidget()
        v.addWidget(self.lista, 1)
        self.vazio = texto_longo("Nenhum serviço cadastrado ainda. Clique em \"Novo serviço\" para cadastrar o primeiro.")
        v.addWidget(self.vazio)
        self.b_editar = botao("Alterar", self.editar)
        self.b_apagar = botao("Apagar", self.apagar, "perigo")
        v.addLayout(fileira(None, self.b_apagar, self.b_editar))
        self.lista.currentItemChanged.connect(lambda *_: self._botoes())
        self.lista.itemDoubleClicked.connect(lambda _i: self.editar())
        self.atualizar()

    def _botoes(self) -> None:
        tem = self.lista.currentItem() is not None
        self.b_editar.setEnabled(tem)
        self.b_apagar.setEnabled(tem)

    def atualizar(self) -> None:
        self.lista.clear()
        for s in self.banco.servicos():
            valor = decimal_br(s["valor"])
            linha = f"{s['apelido']}\n{tabelas.formata_servico(s['codigo'])}" + (f"   {formata_moeda(valor)}" if valor else "")
            item = QListWidgetItem(linha)
            item.setData(Qt.UserRole, s["id"])
            self.lista.addItem(item)
        self.vazio.setVisible(self.lista.count() == 0)
        self.lista.setVisible(self.lista.count() > 0)
        self._botoes()

    def novo(self) -> None:
        d = DialogoServicoSalvo(self)
        if d.exec() == QDialog.Accepted:
            self.banco.salvar_servico(d.dados)
            self.atualizar()
            self.mudou.emit()

    def editar(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            return
        ident = item.data(Qt.UserRole)
        d = DialogoServicoSalvo(self, self.banco.servico(ident))
        if d.exec() == QDialog.Accepted:
            self.banco.salvar_servico(d.dados, ident)
            self.atualizar()
            self.mudou.emit()

    def apagar(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            return
        if perguntar(self, "Apagar serviço", "Apagar este serviço da sua lista? As notas já emitidas não mudam.", "Apagar", "Manter"):
            self.banco.apagar_servico(item.data(Qt.UserRole))
            self.atualizar()
            self.mudou.emit()


class EditorCliente(QWidget):
    """Campos de um cliente: documento, nome, contato e endereço."""

    mudou = Signal()

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(estilo.ESPACO)
        self.documento = QLineEdit()
        self.documento.setPlaceholderText("CPF ou CNPJ")
        self.b_buscar = botao("Buscar dados do CNPJ", self._busca)
        self.b_buscar.setToolTip("Consulta o cadastro público do CNPJ (BrasilAPI) e preenche nome e endereço.")
        self.nome = QLineEdit()
        self.email = QLineEdit()
        self.fone = QLineEdit()
        self.documento.setFixedWidth(190)
        v.addLayout(fileira(
            com_rotulo("CPF ou CNPJ", self.documento), (com_rotulo("Nome ou razão social", self.nome), 1),
            com_rotulo(" ", self.b_buscar),
        ))
        self.situacao = rotulo("", "fraco")
        self.situacao.hide()
        v.addWidget(self.situacao)
        # E-mail, telefone e endereço: a página da nota só mostra quando precisa.
        self.extras = QWidget()
        ve = QVBoxLayout(self.extras)
        ve.setContentsMargins(0, 0, 0, 0)
        ve.setSpacing(estilo.ESPACO)
        ve.addLayout(fileira(com_rotulo("E-mail (opcional)", self.email), com_rotulo("Telefone (opcional)", self.fone)))
        self.endereco = EditorEndereco()
        ve.addWidget(self.endereco)
        v.addWidget(self.extras)
        self.documento.textEdited.connect(self._doc_mudou)
        self.documento.editingFinished.connect(lambda: self.documento.setText(formata_documento(self.documento.text())))
        for campo in (self.nome, self.email, self.fone):
            campo.textEdited.connect(lambda _t: self.mudou.emit())
        self.endereco.mudou.connect(self.mudou.emit)
        self._doc_mudou("")

    def _doc_mudou(self, _texto: str) -> None:
        cnpj = tipo_documento(self.documento.text()) == "CNPJ"
        self.b_buscar.setEnabled(cnpj)
        self.b_buscar.parentWidget().setVisible(cnpj)
        self.mudou.emit()

    def _avisa(self, texto: str) -> None:
        self.situacao.setText(texto)
        self.situacao.setVisible(bool(texto))

    def _busca(self) -> None:
        cnpj = self.documento.text()
        self._avisa("Buscando os dados do CNPJ...")
        self.b_buscar.setEnabled(False)
        em_segundo_plano(self, lambda: consultas.empresa_do_cnpj(cnpj), self._chegou, lambda _e: self._chegou(None))

    def _chegou(self, e) -> None:
        self.b_buscar.setEnabled(tipo_documento(self.documento.text()) == "CNPJ")
        if e is None:
            self._avisa("Não foi possível buscar agora. Preencha o nome e o endereço à mão.")
            return
        self._avisa(f"Situação no cadastro: {e.situacao}." if e.situacao else "")
        self.nome.setText(e.nome)
        if e.email and not self.email.text().strip():
            self.email.setText(e.email)
        if e.fone and not self.fone.text().strip():
            self.fone.setText(e.fone)
        if e.endereco:
            self.endereco.definir(e.endereco)
            self.extras.show()
        self.mudou.emit()

    def tomador(self) -> Tomador:
        return Tomador(
            documento=formata_documento(self.documento.text().strip()) if tipo_documento(self.documento.text()) else self.documento.text().strip(),
            nome=" ".join(self.nome.text().split()), email=self.email.text().strip(), fone=self.fone.text().strip(),
            endereco=self.endereco.endereco(),
        )

    def definir(self, t: Tomador | None) -> None:
        t = t or Tomador()
        self.documento.setText(formata_documento(t.documento))
        self.nome.setText(t.nome)
        self.email.setText(t.email)
        self.fone.setText(t.fone)
        self.endereco.definir(t.endereco)
        self._avisa("")
        self._doc_mudou("")

    def falhas(self) -> list[str]:
        t = self.tomador()
        f = []
        doc_ruim = bool(t.documento) and not tipo_documento(t.documento)
        marca_erro(self.documento, doc_ruim)
        if doc_ruim:
            f.append("O CPF ou CNPJ é inválido.")
        marca_erro(self.nome, not t.nome)
        if not t.nome:
            f.append("Informe o nome.")
        email_ruim = bool(t.email) and not valida_email(t.email)
        marca_erro(self.email, email_ruim)
        if email_ruim:
            f.append("O e-mail não parece válido.")
        return f


class DialogoCliente(QDialog):
    def __init__(self, pai=None, cliente: Tomador | None = None):
        super().__init__(pai)
        self.setWindowTitle("Cliente")
        self.setMinimumWidth(680)
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        self.editor = EditorCliente()
        self.editor.definir(cliente)
        v.addWidget(self.editor)
        self.erro = aviso("", "erro")
        v.addWidget(self.erro)
        v.addLayout(fileira(None, botao("Cancelar", self.reject), botao("Salvar", self._salva, "principal")))
        self.cliente: Tomador | None = None

    def _salva(self) -> None:
        falhas = self.editor.falhas()
        if falhas:
            muda_aviso(self.erro, " ".join(falhas), "erro")
            return
        self.cliente = self.editor.tomador()
        self.accept()


class PaginaClientes(QWidget):
    mudou = Signal()

    def __init__(self, banco: Banco):
        super().__init__()
        self.setObjectName("pagina")
        self.banco = banco
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        v.addLayout(fileira((cabecalho("Clientes", "Quem recebe nota fica salvo aqui sozinho, depois da primeira emissão."), 1), botao("Novo cliente", self.novo, "principal"),
        ))
        self.busca = QLineEdit()
        self.busca.setPlaceholderText("Procurar por nome, CPF ou CNPJ")
        self.busca.setClearButtonEnabled(True)
        v.addWidget(self.busca)
        self.lista = QListWidget()
        v.addWidget(self.lista, 1)
        self.vazio = texto_longo("Nenhum cliente encontrado.")
        v.addWidget(self.vazio)
        self.b_editar = botao("Alterar", self.editar)
        self.b_apagar = botao("Apagar", self.apagar, "perigo")
        v.addLayout(fileira(None, self.b_apagar, self.b_editar))
        self.busca.textChanged.connect(lambda _t: self.atualizar())
        self.lista.currentItemChanged.connect(lambda *_: self._botoes())
        self.lista.itemDoubleClicked.connect(lambda _i: self.editar())
        self.atualizar()

    def _botoes(self) -> None:
        tem = self.lista.currentItem() is not None
        self.b_editar.setEnabled(tem)
        self.b_apagar.setEnabled(tem)

    def atualizar(self) -> None:
        self.lista.clear()
        for ident, t in self.banco.clientes(self.busca.text()):
            cidade = tabelas.nome_municipio(t.endereco.municipio)
            detalhe = "   ".join(p for p in (formata_documento(t.documento), cidade) if p)
            item = QListWidgetItem(f"{t.nome}\n{detalhe}" if detalhe else t.nome)
            item.setData(Qt.UserRole, ident)
            self.lista.addItem(item)
        self.vazio.setVisible(self.lista.count() == 0)
        self.lista.setVisible(self.lista.count() > 0)
        self._botoes()

    def novo(self) -> None:
        d = DialogoCliente(self)
        if d.exec() == QDialog.Accepted:
            self.banco.salvar_cliente(d.cliente)
            self.atualizar()
            self.mudou.emit()

    def editar(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            return
        ident = item.data(Qt.UserRole)
        d = DialogoCliente(self, self.banco.cliente(ident))
        if d.exec() == QDialog.Accepted:
            self.banco.salvar_cliente(d.cliente, ident)
            self.atualizar()
            self.mudou.emit()

    def apagar(self) -> None:
        item = self.lista.currentItem()
        if item is None:
            return
        if perguntar(self, "Apagar cliente", "Apagar este cliente do cadastro? As notas já emitidas não mudam.", "Apagar", "Manter"):
            self.banco.apagar_cliente(item.data(Qt.UserRole))
            self.atualizar()
            self.mudou.emit()
