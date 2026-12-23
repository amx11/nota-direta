"""Página "Nova nota": cliente, serviço e valor; o resto o programa preenche."""
from __future__ import annotations

import copy
import datetime as dt
import os
from decimal import Decimal

from PySide6.QtCore import QDate, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import banco as B, dps, simples, tabelas
from ..documentos import decimal_br, formata_documento, formata_moeda, formata_percentual
from ..emissao import Emissor, Resultado, dicas_para, sugestao_fiscal
from . import estilo
from .componentes import (
    CampoDinheiro,
    CampoMunicipio,
    CampoPercentual,
    Ocupado,
    aviso,
    botao,
    cabecalho,
    combo,
    cartao,
    com_rotulo,
    em_segundo_plano,
    fileira,
    informar,
    linha,
    marca_erro,
    muda_aviso,
    rotulo,
    texto_longo,
)
from .pagina_cadastros import DialogoServico, DialogoServicoSalvo, EditorCliente, descricao_indop

LIMITE_MEI_PADRAO = Decimal("81000.00")  # LC 123/2006, art. 18-A, § 1º
LARGURA_RESUMO = 300


class PaginaNota(QWidget):
    emitiu = Signal()          # uma nota mudou de estado: as listas se atualizam
    pedir_empresa = Signal()   # falta configurar a empresa ou o certificado

    def __init__(self, emissor: Emissor):
        super().__init__()
        self.setObjectName("pagina")
        self.emissor = emissor
        self.banco = emissor.banco
        self.id_registro: int | None = None
        self.codigo = ""           # código de tributação nacional escolhido
        self._fiscal: dict = {}    # nbs, ind_op, cclass, cst, ativ_sn do serviço em uso
        self._ultimo: Resultado | None = None
        self._montando = False

        self.pilha = QStackedWidget()
        fora = QVBoxLayout(self)
        fora.setContentsMargins(0, 0, 0, 0)
        fora.addWidget(self.pilha)
        self.pilha.addWidget(self._monta_formulario())
        self.pilha.addWidget(self._monta_resultado())
        self.ocupado = Ocupado(self)

        self._relogio = QTimer(self)
        self._relogio.setSingleShot(True)
        self._relogio.setInterval(200)
        self._relogio.timeout.connect(self.conferir)
        self.nova()

    # --- montagem -----------------------------------------------------------------
    def _monta_formulario(self) -> QWidget:
        pagina = QWidget()
        h = fileira(espaco=estilo.MARGEM)
        h.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        pagina.setLayout(h)

        # Coluna do formulário, rolável
        rolo = QScrollArea()
        rolo.setWidgetResizable(True)
        rolo.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        miolo = QWidget()
        v = QVBoxLayout(miolo)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(16)
        self.titulo = cabecalho("Nova nota", "Preencha os três blocos e clique em Emitir.")
        v.addWidget(self.titulo)
        self.faixa_config = aviso("", "atencao")
        self.b_config = botao("Configurar agora", self.pedir_empresa.emit)
        v.addLayout(fileira(self.faixa_config, self.b_config))

        # 1. Cliente
        c1, l1 = cartao()
        l1.addWidget(rotulo("1. Para quem", "secao"))
        self.clientes = combo()
        self.sem_cliente = QCheckBox("Consumidor sem CPF na nota")
        l1.addLayout(fileira((com_rotulo("Cliente já cadastrado", self.clientes), 1), None))
        l1.addWidget(self.sem_cliente)
        self.cliente = EditorCliente()
        l1.addWidget(self.cliente)
        self.b_endereco = botao("Informar e-mail e endereço do cliente", self._mostra_endereco, "link")
        l1.addWidget(self.b_endereco)
        self.motivo_cliente = texto_longo("")
        l1.addWidget(self.motivo_cliente)
        v.addWidget(c1)

        # 2. Serviço
        c2, l2 = cartao()
        l2.addWidget(rotulo("2. O que foi feito", "secao"))
        self.servicos = combo()
        self.b_outro = botao("Procurar outro serviço", self._procura_servico)
        l2.addLayout(fileira((com_rotulo("Serviço", self.servicos), 1), com_rotulo(" ", self.b_outro)))
        self.rot_servico = texto_longo("")
        l2.addWidget(self.rot_servico)
        self.b_guardar_servico = botao("Guardar em Meus serviços", self._guarda_servico, "link")
        l2.addWidget(self.b_guardar_servico)
        self.descricao = QPlainTextEdit()
        self.descricao.setPlaceholderText("Descreva o serviço como quer que apareça na nota")
        self.descricao.setFixedHeight(76)
        l2.addWidget(com_rotulo("Descrição na nota", self.descricao))
        self.data = QDateEdit()
        self.data.setCalendarPopup(True)
        self.data.setDisplayFormat("dd/MM/yyyy")
        self.onde = combo()
        l2.addLayout(fileira(com_rotulo("Data do serviço", self.data), (com_rotulo("Como foi prestado", self.onde), 1)))
        v.addWidget(c2)

        # 3. Valor
        c3, l3 = cartao()
        l3.addWidget(rotulo("3. Quanto", "secao"))
        self.valor = CampoDinheiro(grande=True)
        self.valor.setMaximumWidth(260)
        l3.addLayout(fileira(com_rotulo("Valor do serviço (R$)", self.valor), None))
        v.addWidget(c3)

        # Mais opções
        self.b_mais = botao("Mostrar mais opções (retenção, desconto, observações)", self._alterna_mais, "link")
        v.addWidget(self.b_mais)
        self.c_mais, lm = cartao()
        lm.addWidget(rotulo("Mais opções", "secao"))
        self.cidade = CampoMunicipio()
        lm.addLayout(fileira(com_rotulo(
            "Cidade onde o serviço foi prestado", self.cidade,
            "Em branco vale a cidade da sua empresa.",
        ), None))
        self.iss_retido = QCheckBox("O cliente retém o ISS")
        self.iss_retido.setToolTip("Marque quando o cliente desconta o ISS do pagamento e recolhe o imposto no seu lugar.")
        lm.addWidget(self.iss_retido)
        self.aliquota = CampoPercentual()
        self.aliquota.setMaximumWidth(140)
        self.rot_aliquota = com_rotulo(
            "Alíquota do ISS retido (%)", self.aliquota,
            "No Simples Nacional é a alíquota efetiva do ISS do mês anterior (LC 123, art. 21, § 4º). "
            "Em branco, o programa calcula pelo faturamento informado em Minha empresa.",
        )
        lm.addLayout(fileira(self.rot_aliquota, None))
        self.desconto = CampoDinheiro()
        self.ret_irrf = CampoDinheiro()
        self.ret_csll = CampoDinheiro()
        self.ret_cp = CampoDinheiro()
        self.desconto.setMaximumWidth(180)
        lm.addLayout(fileira(
            com_rotulo("Desconto (R$)", self.desconto, "Desconto incondicionado: reduz o valor sobre o qual o imposto é calculado."), None,
        ))
        lm.addLayout(fileira(
            com_rotulo("IRRF retido (R$)", self.ret_irrf), com_rotulo("CSLL retida (R$)", self.ret_csll),
            com_rotulo("INSS retido (R$)", self.ret_cp),
        ))
        self.perc_sn = CampoPercentual()
        self.perc_sn.setMaximumWidth(140)
        self.rot_perc_sn = com_rotulo(
            "Tributos aproximados no Simples (%)", self.perc_sn,
            "Percentual que sai na nota (Lei 12.741/2012). Em branco, o programa calcula a alíquota efetiva pelo faturamento.",
        )
        lm.addLayout(fileira(self.rot_perc_sn, None))
        self.nbs = combo(abrevia=True)
        lm.addWidget(com_rotulo("Código NBS", self.nbs, "Nomenclatura Brasileira de Serviços, exigida desde 01/10/2026."))
        self.informacoes = QPlainTextEdit()
        self.informacoes.setPlaceholderText("Observações que saem na nota (opcional)")
        self.informacoes.setFixedHeight(60)
        lm.addWidget(com_rotulo("Observações", self.informacoes))
        self.c_mais.hide()
        v.addWidget(self.c_mais)
        v.addStretch(1)
        rolo.setWidget(miolo)
        rolo.setMaximumWidth(900)  # em tela larga os campos não esticam além do confortável
        h.addWidget(rolo, 1)

        # Coluna do resumo, fixa
        cr, lr = cartao()
        cr.setFixedWidth(LARGURA_RESUMO)
        lr.addWidget(rotulo("Resumo", "secao"))
        self.selo = rotulo("", "selo_teste")
        lr.addLayout(fileira(self.selo, None))
        self.r_valor = rotulo("R$ 0,00", "valor_grande")
        lr.addWidget(rotulo("Valor da nota"))
        lr.addWidget(self.r_valor)
        lr.addWidget(linha())
        self.r_tributos = texto_longo("", "rotulo")
        lr.addWidget(self.r_tributos)
        self.r_liquido_rot = rotulo("Você recebe")
        self.r_liquido = rotulo("", "numero")
        lr.addWidget(self.r_liquido_rot)
        lr.addWidget(self.r_liquido)
        lr.addWidget(linha())
        self.r_pendencias = aviso("", "atencao")
        lr.addWidget(self.r_pendencias)
        self.r_avisos = aviso("", "neutro")
        lr.addWidget(self.r_avisos)
        lr.addStretch(1)
        self.b_emitir = botao("Emitir nota", self.emitir, "principal")
        lr.addWidget(self.b_emitir)
        self.b_rascunho = botao("Salvar rascunho", self.salvar_rascunho)
        self.b_limpar = botao("Limpar", self.nova)
        lr.addLayout(fileira(self.b_rascunho, self.b_limpar))
        h.addWidget(cr, 0, Qt.AlignTop)
        cr.setMinimumHeight(460)
        h.addStretch(0)

        # Ligações: qualquer mudança refaz a conferência
        self.clientes.activated.connect(self._escolheu_cliente)
        self.sem_cliente.toggled.connect(self._sem_cliente_mudou)
        self.cliente.mudou.connect(self.agendar)
        self.servicos.activated.connect(self._escolheu_servico)
        self.descricao.textChanged.connect(self.agendar)
        self.data.dateChanged.connect(lambda _d: self.agendar())
        self.onde.activated.connect(lambda _i: self.agendar())
        self.valor.mudou.connect(self.agendar)
        self.cidade.mudou.connect(self.agendar)
        self.iss_retido.toggled.connect(lambda _m: self.agendar())
        for campo in (self.aliquota, self.desconto, self.ret_irrf, self.ret_csll, self.ret_cp, self.perc_sn):
            campo.mudou.connect(self.agendar)
        self.nbs.activated.connect(lambda _i: self.agendar())
        self.informacoes.textChanged.connect(self.agendar)
        return pagina

    def _monta_resultado(self) -> QWidget:
        pagina = QWidget()
        v = QVBoxLayout(pagina)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(16)
        self.res_titulo = cabecalho("", "")
        v.addWidget(self.res_titulo)
        c, l = cartao()
        self.res_faixa = aviso("", "certo")
        l.addWidget(self.res_faixa)
        self.res_dados = texto_longo("", "rotulo")
        self.res_dados.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.res_dados)
        self.res_motivos = texto_longo("", "rotulo")
        self.res_motivos.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.res_motivos)
        self.b_pdf = botao("Abrir a nota (PDF)", self._abre_pdf, "principal")
        self.b_salvar_pdf = botao("Salvar PDF em...", self._salva_pdf)
        self.b_chave = botao("Copiar a chave", self._copia_chave)
        self.b_pasta = botao("Abrir a pasta", self._abre_pasta)
        l.addLayout(fileira(self.b_pdf, self.b_salvar_pdf, self.b_chave, self.b_pasta, None))
        self.b_corrigir = botao("Voltar e corrigir", self._corrigir, "principal")
        self.b_conferir = botao("Conferir com o governo", self._conferir_governo, "principal")
        l.addLayout(fileira(self.b_corrigir, self.b_conferir, None))
        v.addWidget(c)
        v.addLayout(fileira(botao("Emitir outra nota", self.nova), None))
        v.addStretch(1)
        return pagina

    # --- estado inicial e listas ----------------------------------------------------
    def nova(self) -> None:
        """Formulário limpo para uma nota nova."""
        self.carregar(self.emissor.nova_nota(), None)

    def atualizar_listas(self) -> None:
        self._montando = True
        atual_c, atual_s = self.clientes.currentData(), self.servicos.currentData()
        self.clientes.clear()
        self.clientes.addItem("Escolher...", None)
        for ident, t in self.banco.clientes():
            doc = formata_documento(t.documento)
            self.clientes.addItem(f"{t.nome}  {doc}" if doc else t.nome, ident)
        i = self.clientes.findData(atual_c)
        self.clientes.setCurrentIndex(i if i >= 0 else 0)
        self.clientes.setEnabled(self.clientes.count() > 1)
        self.servicos.clear()
        self.servicos.addItem("Escolher...", None)
        for s in self.banco.servicos():
            self.servicos.addItem(s["apelido"], s["id"])
        i = self.servicos.findData(atual_s)
        self.servicos.setCurrentIndex(i if i >= 0 else 0)
        self._montando = False

    def atualizar_configuracao(self) -> None:
        """Chamado quando a empresa, o certificado ou o ambiente mudam."""
        em = self.banco.emitente()
        from .. import certificado

        falta = []
        if em is None or not em.documento:
            falta.append("os dados da empresa")
        if not certificado.ha_guardado() and self.emissor._cert is None:
            falta.append("o certificado digital")
        texto = f"Antes de emitir, cadastre {' e '.join(falta)}." if falta else ""
        muda_aviso(self.faixa_config, texto, "atencao")
        self.b_config.setVisible(bool(falta))
        teste = self.banco.ambiente() != "1"
        self.selo.setObjectName("selo_teste" if teste else "selo_producao")
        self.selo.setText("AMBIENTE DE TESTE" if teste else "PRODUÇÃO")
        self.selo.style().unpolish(self.selo)
        self.selo.style().polish(self.selo)
        self.b_emitir.setText("Emitir nota de teste" if teste else "Emitir nota")
        regime = em.regime if em else dps.MEI
        simples_nac = regime == dps.SIMPLES
        for w in (self.iss_retido, self.rot_aliquota, self.rot_perc_sn, self.ret_irrf.parentWidget(), self.ret_csll.parentWidget(), self.ret_cp.parentWidget()):
            w.setVisible(simples_nac)
        self.agendar()

    # --- carregar e ler a tela --------------------------------------------------------
    def carregar(self, nota: dps.Nota, ident: int | None) -> None:
        """Mostra a nota no formulário (nova, rascunho, recusada ou cópia)."""
        self._montando = True
        self.id_registro = ident
        self.pilha.setCurrentIndex(0)
        self.atualizar_listas()
        self.clientes.setCurrentIndex(0)
        self.servicos.setCurrentIndex(0)
        self.sem_cliente.setChecked(False)
        self.cliente.definir(nota.tomador)
        self.cliente.extras.setVisible(bool(not nota.tomador.endereco.vazio() or nota.tomador.email or nota.tomador.fone))
        self.codigo = nota.servico.codigo
        self._fiscal = {
            "nbs": nota.servico.nbs, "ind_op": nota.trib.ind_op, "cclass": nota.trib.cclass, "cst": nota.trib.cst,
            "ativ_sn": nota.servico.ativ_sn,
        }
        self.descricao.setPlainText(nota.servico.descricao)
        d = nota.competencia or dt.date.today()
        self.data.setDate(QDate(d.year, d.month, d.day))
        self.data.setMaximumDate(QDate.currentDate())
        self.valor.definir(nota.valor if nota.valor else None)
        em = self.banco.emitente()
        self.cidade.definir(nota.servico.municipio_prestacao if em and nota.servico.municipio_prestacao != em.municipio else "")
        self.iss_retido.setChecked(nota.trib.retencao_iss == "2")
        self.aliquota.definir(nota.trib.aliquota_iss)
        self.desconto.definir(nota.trib.desconto_incondicionado)
        self.ret_irrf.definir(nota.trib.ret_irrf)
        self.ret_csll.definir(nota.trib.ret_csll)
        self.ret_cp.definir(nota.trib.ret_cp)
        self.perc_sn.definir(None)
        self.informacoes.setPlainText(nota.servico.informacoes)
        self._mostra_servico()
        tem_extras = bool(
            nota.trib.retencao_iss == "2" or nota.trib.desconto_incondicionado or nota.trib.ret_irrf or nota.trib.ret_csll
            or nota.trib.ret_cp or nota.servico.informacoes or self.cidade.codigo()
        )
        self.c_mais.setVisible(tem_extras)
        self._texto_mais()
        self._montando = False
        self.atualizar_configuracao()
        self.conferir()

    def nota_da_tela(self) -> dps.Nota:
        nota = self.emissor.nova_nota()
        em = nota.emitente
        if not self.sem_cliente.isChecked():
            nota.tomador = self.cliente.tomador()
        nota.servico = dps.Servico(
            codigo=self.codigo,
            descricao=self.descricao.toPlainText().strip(),
            nbs=self.nbs.currentData() or self._fiscal.get("nbs", ""),
            municipio_prestacao=self.cidade.codigo() or em.municipio,
            ativ_sn=self._fiscal.get("ativ_sn", ""),
            informacoes=self.informacoes.toPlainText().strip(),
        )
        t = nota.trib
        t.ind_op = self.onde.currentData() or self._fiscal.get("ind_op", "")
        t.cclass = self._fiscal.get("cclass") or "000001"
        t.cst = t.cclass[:3]
        t.desconto_incondicionado = self.desconto.valor() or None
        if em.regime == dps.SIMPLES:
            t.retencao_iss = "2" if self.iss_retido.isChecked() else "1"
            t.aliquota_iss = self.aliquota.valor() if self.iss_retido.isChecked() else None
            t.ret_irrf = self.ret_irrf.valor() or None
            t.ret_csll = self.ret_csll.valor() or None
            t.ret_cp = self.ret_cp.valor() or None
            t.perc_tributos_sn = self.perc_sn.valor()
        nota.valor = self.valor.valor() or Decimal("0")
        q = self.data.date()
        nota.competencia = dt.date(q.year(), q.month(), q.day())
        return nota

    # --- reações ------------------------------------------------------------------------
    def agendar(self) -> None:
        if not self._montando:
            self._relogio.start()

    def _escolheu_cliente(self, _i: int) -> None:
        ident = self.clientes.currentData()
        if ident is None:
            return
        t = self.banco.cliente(ident)
        if t:
            self.sem_cliente.setChecked(False)
            self.cliente.definir(t)
            self.cliente.extras.setVisible(not t.endereco.vazio())
        self.conferir()

    def _sem_cliente_mudou(self, marcado: bool) -> None:
        self.cliente.setEnabled(not marcado)
        self.clientes.setEnabled(not marcado and self.clientes.count() > 1)
        self.agendar()

    def _mostra_endereco(self) -> None:
        self.cliente.extras.show()
        self.cliente.endereco.cep.setFocus()
        self.agendar()

    def _escolheu_servico(self, _i: int) -> None:
        ident = self.servicos.currentData()
        s = self.banco.servico(ident) if ident is not None else None
        if not s:
            return
        self.codigo = s["codigo"]
        self._fiscal = {k: s.get(k, "") for k in ("nbs", "ind_op", "cclass", "cst", "ativ_sn")}
        if s["descricao"]:
            self.descricao.setPlainText(s["descricao"])
        elif not self.descricao.toPlainText().strip():
            self.descricao.setPlainText(s["apelido"])
        valor = decimal_br(s["valor"])
        if valor and not self.valor.valor():
            self.valor.definir(valor)
        self._mostra_servico()
        self.conferir()

    def _procura_servico(self) -> None:
        d = DialogoServico(self)
        if d.exec() != QDialog.Accepted:
            return
        self.codigo = d.codigo
        self._fiscal = sugestao_fiscal(d.codigo)
        self.servicos.setCurrentIndex(0)
        self._mostra_servico()
        self.conferir()

    def _guarda_servico(self) -> None:
        d = DialogoServicoSalvo(self, {"codigo": self.codigo, "descricao": self.descricao.toPlainText().strip(), **self._fiscal})
        if d.exec() == QDialog.Accepted:
            ident = self.banco.salvar_servico(d.dados)
            self.atualizar_listas()
            self.servicos.setCurrentIndex(max(0, self.servicos.findData(ident)))
            self.emitiu.emit()

    def _mostra_servico(self) -> None:
        s = tabelas.servico(self.codigo)
        self.rot_servico.setText(f"{tabelas.formata_servico(s[0])}  {s[1]}" if s else "Escolha um dos seus serviços ou procure na lista nacional.")
        self.b_guardar_servico.setVisible(bool(s) and self.servicos.currentData() is None)
        self.onde.clear()
        for cod in tabelas.indops_do_servico(self.codigo):
            if tabelas.indops().get(cod, {}).get("nfse"):
                self.onde.addItem(descricao_indop(cod), cod)
        i = self.onde.findData(self._fiscal.get("ind_op", ""))
        self.onde.setCurrentIndex(max(0, i))
        self.onde.parentWidget().setVisible(self.onde.count() > 1)
        self.nbs.clear()
        for cod, desc in tabelas.nbs_do_servico(self.codigo):
            self.nbs.addItem(f"{tabelas.formata_nbs(cod)}  {desc}", cod)
        i = self.nbs.findData(self._fiscal.get("nbs", ""))
        self.nbs.setCurrentIndex(max(0, i))

    def _alterna_mais(self) -> None:
        self.c_mais.setVisible(not self.c_mais.isVisible())
        self._texto_mais()

    def _texto_mais(self) -> None:
        self.b_mais.setText(
            "Esconder as opções extras" if self.c_mais.isVisible() else "Mostrar mais opções (retenção, desconto, observações)"
        )

    # --- conferência ao vivo ---------------------------------------------------------------
    def conferir(self) -> list[dps.Problema]:
        nota = self.nota_da_tela()
        em = nota.emitente
        pronta = copy.deepcopy(nota)
        pronta.emissao = dps.agora_para_emissao()
        pronta.numero = max(1, pronta.numero)
        self.emissor.completar(pronta)
        problemas = dps.validar(pronta, self.emissor.leiaute())
        impeditivos = dps.impeditivos(problemas)

        # Endereço do cliente: aparece sozinho quando a nota exige
        motivo = dps.exige_tomador_com_endereco(pronta)
        t = nota.tomador
        if (motivo or not t.endereco.vazio() or t.email or t.fone) and not self.sem_cliente.isChecked():
            self.cliente.extras.show()
        self.b_endereco.setVisible(not self.cliente.extras.isVisible() and not self.sem_cliente.isChecked())
        self.motivo_cliente.setText(f"Esta nota precisa do cliente identificado com endereço: {motivo}." if motivo else "")
        self.motivo_cliente.setVisible(bool(motivo))

        # Valores
        valor = nota.valor
        self.r_valor.setText(formata_moeda(valor))
        desconto = nota.trib.desconto_incondicionado or Decimal("0")
        retido = sum((v or Decimal("0")) for v in (nota.trib.ret_irrf, nota.trib.ret_csll, nota.trib.ret_cp))
        iss_retido = Decimal("0")
        linhas = []
        if em.regime == dps.MEI:
            ano = (nota.competencia or dt.date.today()).year
            feito = self.banco.total_do_ano(nota.ambiente, ano)
            limite = Decimal(str(self.banco.ler("limite_mei", LIMITE_MEI_PADRAO)))
            linhas.append("MEI não destaca imposto na nota: o que você paga é o DAS mensal, de valor fixo.")
            linhas.append(f"Notas emitidas por aqui em {ano}: {formata_moeda(feito)} de {formata_moeda(limite)} do limite anual do MEI.")
            if feito + valor > limite:
                linhas.append("Com esta nota o total do ano passa do limite do MEI. Fale com seu contador antes de emitir.")
        elif em.regime == dps.SIMPLES:
            calc = None
            try:
                calc = self.emissor.calculo_simples(self.codigo, pronta.servico.ativ_sn) if self.codigo else None
            except simples.SimplesErro as e:
                linhas.append(str(e))
            perc = nota.trib.perc_tributos_sn if nota.trib.perc_tributos_sn is not None else (calc.efetiva if calc else None)
            if perc is not None:
                base = max(valor - desconto, Decimal("0"))
                anexo = f"Anexo {calc.anexo}, " if calc and nota.trib.perc_tributos_sn is None else ""
                linhas.append(
                    f"Simples Nacional ({anexo}alíquota efetiva de {formata_percentual(perc)}): cerca de "
                    f"{formata_moeda(base * perc / 100)} de tributos, pagos no DAS do mês."
                )
            elif self.banco.ler("rbt12") is None:
                linhas.append("Para calcular os tributos, informe o faturamento dos últimos 12 meses em Minha empresa.")
            if nota.trib.retencao_iss == "2":
                aliq = pronta.trib.aliquota_iss
                if aliq is not None:
                    iss_retido = ((valor - desconto) * aliq / 100).quantize(Decimal("0.01"))
                    linhas.append(f"ISS retido pelo cliente ({formata_percentual(aliq)}): {formata_moeda(iss_retido)}.")
        self.r_tributos.setText("\n\n".join(linhas))
        liquido = valor - desconto - retido - iss_retido
        mostra_liquido = bool(desconto or retido or iss_retido)
        self.r_liquido_rot.setVisible(mostra_liquido)
        self.r_liquido.setVisible(mostra_liquido)
        self.r_liquido.setText(formata_moeda(liquido))

        # Pendências: só depois de o usuário começar a preencher
        comecou = bool(self.codigo or valor or self.descricao.toPlainText().strip() or nota.tomador.documento)
        if impeditivos and comecou:
            itens = [f"- {p.texto}" for p in impeditivos[:6]]
            if len(impeditivos) > 6:
                itens.append(f"- e mais {len(impeditivos) - 6}")
            muda_aviso(self.r_pendencias, "Falta para emitir:\n" + "\n".join(itens), "atencao")
        else:
            muda_aviso(self.r_pendencias, "", "atencao")
        avisos = [p.texto for p in problemas if p.aviso]
        muda_aviso(self.r_avisos, "\n".join(avisos), "neutro")
        marca_erro(self.valor, comecou and valor <= 0)
        marca_erro(self.descricao, comecou and not self.descricao.toPlainText().strip())
        configurado = not self.faixa_config.isVisible()
        self.b_emitir.setEnabled(configurado and not impeditivos)
        self.b_rascunho.setEnabled(comecou)
        return problemas

    # --- ações -----------------------------------------------------------------------------
    def salvar_rascunho(self) -> None:
        nota = self.nota_da_tela()
        if self.id_registro is not None:
            reg = self.banco.nota(self.id_registro)
            if reg:
                nota.numero = reg["numero"]
        self.id_registro = self.emissor.salvar_rascunho(nota, self.id_registro)
        self.emitiu.emit()
        informar(self, "Rascunho salvo", "A nota ficou em Notas, como rascunho. Nada foi enviado ao governo.")

    def emitir(self) -> None:
        if dps.impeditivos(self.conferir()):
            return
        nota = self.nota_da_tela()
        ident = self.id_registro
        self.ocupado.mostrar("Assinando e enviando a nota ao governo")
        self.b_emitir.setEnabled(False)
        em_segundo_plano(self, lambda: self.emissor.emitir(nota, ident), self._terminou, self._falhou)

    def _falhou(self, erro: str) -> None:
        self.ocupado.esconder()
        self.b_emitir.setEnabled(True)
        informar(
            self, "Algo deu errado",
            "O programa encontrou um erro que não esperava ao emitir. Nada garante que a nota foi enviada: "
            "abra Notas e use \"Conferir com o governo\" antes de tentar de novo.", erro, erro=True,
        )
        self.emitiu.emit()

    def _terminou(self, r: Resultado) -> None:
        self.ocupado.esconder()
        self.mostrar_resultado(r)
        self.emitiu.emit()

    def mostrar_resultado(self, r: Resultado) -> None:
        self._ultimo = r
        self.id_registro = r.nota_id
        if not r.ok and r.situacao == B.RASCUNHO and r.problemas:
            self.pilha.setCurrentIndex(0)
            self.conferir()
            informar(self, "Dados para corrigir", r.texto, "\n".join(f"- {p.texto}" for p in dps.impeditivos(r.problemas)), erro=True)
            return
        self.pilha.setCurrentIndex(1)
        reg = self.banco.nota(r.nota_id) if r.nota_id is not None else None
        teste = bool(reg) and reg["ambiente"] != "1"
        emitida = r.ok and r.situacao == B.AUTORIZADA
        for b in (self.b_pdf, self.b_salvar_pdf, self.b_chave, self.b_pasta):
            b.setVisible(emitida)
        self.b_corrigir.setVisible(r.situacao in (B.REJEITADA, B.RASCUNHO))
        self.b_conferir.setVisible(r.situacao == B.INCERTA)
        titulo = self.res_titulo.findChild(type(self.res_faixa), "titulo")
        if emitida:
            titulo.setText("Nota emitida" + (" (teste)" if teste else ""))
            muda_aviso(
                self.res_faixa,
                r.texto + (" Emitida no ambiente de teste: não tem valor fiscal." if teste else " O governo já registrou a nota."),
                "atencao" if teste else "certo",
            )
            cliente = reg["cliente_nome"] or "Consumidor não identificado"
            self.res_dados.setText(
                f"Número: {r.numero_nfse}\nCliente: {cliente}\nValor: {formata_moeda(Decimal(reg['valor']))}\nChave de acesso: {r.chave}"
            )
            self.res_motivos.setText("Avisos do governo:\n" + "\n".join(r.mensagens) if r.mensagens else "")
        elif r.situacao == B.INCERTA:
            titulo.setText("Sem resposta do governo")
            muda_aviso(self.res_faixa, r.texto, "atencao")
            self.res_dados.setText("A nota ficou guardada com o número reservado. Nada será enviado em dobro.")
            self.res_motivos.setText("\n".join(r.mensagens))
        else:
            titulo.setText("A nota não foi emitida")
            muda_aviso(self.res_faixa, r.texto, "erro")
            self.res_dados.setText("Motivo informado:" if r.mensagens else "")
            dicas = dicas_para(r.mensagens)
            self.res_motivos.setText(
                "\n".join(f"- {m}" for m in r.mensagens) + ("\n\nO que fazer:\n" + "\n".join(f"- {d}" for d in dicas) if dicas else "")
            )
        self.res_motivos.setVisible(bool(self.res_motivos.text()))
        self.res_dados.setVisible(bool(self.res_dados.text()))

    def _corrigir(self) -> None:
        self.pilha.setCurrentIndex(0)
        self.conferir()

    def _conferir_governo(self) -> None:
        ident = self.id_registro
        if ident is None:
            return
        self.ocupado.mostrar("Perguntando ao governo se a nota foi gerada")
        em_segundo_plano(self, lambda: self.emissor.resolver(ident), self._terminou, self._falhou)

    def _abre_pdf(self) -> None:
        self._com_pdf(lambda caminho: QDesktopServices.openUrl(QUrl.fromLocalFile(str(caminho))))

    def _com_pdf(self, depois) -> None:
        ident = self.id_registro
        if ident is None:
            return
        try:
            depois(self.emissor.exportar_pdf(ident))
        except (OSError, ValueError) as e:
            informar(self, "Não foi possível gerar o PDF", "O arquivo não pôde ser gravado. Feche o PDF se ele estiver aberto e tente de novo.", str(e), erro=True)

    def _salva_pdf(self) -> None:
        ident = self.id_registro
        reg = self.banco.nota(ident) if ident is not None else None
        if not reg:
            return
        sugestao = os.path.join(str(self.banco.ler("ultima_pasta", os.path.expanduser("~/Documents"))), self.emissor.nome_base(reg) + ".pdf")
        caminho, _ = QFileDialog.getSaveFileName(self, "Salvar a nota em PDF", sugestao, "PDF (*.pdf)")
        if not caminho:
            return
        from pathlib import Path

        destino = Path(caminho)
        self.banco.gravar("ultima_pasta", str(destino.parent))
        try:
            gerado = self.emissor.exportar_pdf(ident, destino.parent)
            if gerado != destino:
                gerado.replace(destino)
        except (OSError, ValueError) as e:
            informar(self, "Não foi possível salvar", "O arquivo não pôde ser gravado nessa pasta.", str(e), erro=True)

    def _copia_chave(self) -> None:
        if self._ultimo and self._ultimo.chave:
            QGuiApplication.clipboard().setText(self._ultimo.chave)
            self.b_chave.setText("Chave copiada")
            QTimer.singleShot(2000, lambda: self.b_chave.setText("Copiar a chave"))

    def _abre_pasta(self) -> None:
        reg = self.banco.nota(self.id_registro) if self.id_registro is not None else None
        if reg:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.emissor.pasta_da_nota(reg))))
