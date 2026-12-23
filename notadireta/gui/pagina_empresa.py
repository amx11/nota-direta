"""Página "Minha empresa": dados do emitente, certificado digital e ambiente."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import certificado, consultas, dps, sefin, simples, tabelas
from ..documentos import formata_cnpj, formata_documento, formata_percentual, tipo_documento, valida_email
from ..emissao import Emissor
from . import estilo
from .componentes import (
    CampoDinheiro,
    CampoMunicipio,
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
    marca_erro,
    muda_aviso,
    perguntar,
    rotulo,
    texto_longo,
)


class DialogoCertificado(QDialog):
    """Escolhe o arquivo do certificado A1 e pede a senha."""

    def __init__(self, pai=None):
        super().__init__(pai)
        self.setWindowTitle("Certificado digital")
        self.setMinimumWidth(560)
        self.cert: certificado.Certificado | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(estilo.ESPACO)
        v.addWidget(texto_longo(
            "O governo só aceita nota enviada com certificado digital ICP-Brasil do tipo A1 (arquivo .pfx ou .p12). "
            "Serve o e-CNPJ da empresa; para MEI serve também o e-CPF do titular. "
            "O arquivo e a senha ficam guardados neste computador, protegidos pelo seu usuário do Windows."
        ))
        self.arquivo = QLineEdit()
        self.arquivo.setReadOnly(True)
        self.arquivo.setPlaceholderText("Nenhum arquivo escolhido")
        v.addLayout(fileira(com_rotulo("Arquivo do certificado", self.arquivo), com_rotulo(" ", botao("Escolher arquivo", self._escolhe))))
        self.senha = QLineEdit()
        self.senha.setEchoMode(QLineEdit.Password)
        v.addWidget(com_rotulo("Senha do certificado", self.senha))
        self.erro = aviso("", "erro")
        v.addWidget(self.erro)
        v.addLayout(fileira(None, botao("Cancelar", self.reject), botao("Usar este certificado", self._aceita, "principal")))
        self.senha.returnPressed.connect(self._aceita)

    def _escolhe(self) -> None:
        caminho, _ = QFileDialog.getOpenFileName(self, "Escolher o certificado", str(Path.home()), "Certificado A1 (*.pfx *.p12)")
        if caminho:
            self.arquivo.setText(caminho)
            self.senha.setFocus()

    def _aceita(self) -> None:
        if not self.arquivo.text():
            muda_aviso(self.erro, "Escolha o arquivo do certificado.", "erro")
            return
        try:
            dados = Path(self.arquivo.text()).read_bytes()
            self.cert = certificado.guardar(dados, self.senha.text())
        except OSError as e:
            muda_aviso(self.erro, f"Não foi possível ler o arquivo: {e}", "erro")
            return
        except certificado.CertificadoErro as e:
            muda_aviso(self.erro, str(e), "erro")
            return
        self.accept()


class PaginaEmpresa(QWidget):
    mudou = Signal()

    def __init__(self, emissor: Emissor):
        super().__init__()
        self.setObjectName("pagina")
        self.emissor = emissor
        self.banco = emissor.banco
        fora = QVBoxLayout(self)
        fora.setContentsMargins(0, 0, 0, 0)
        rolo = QScrollArea()
        rolo.setWidgetResizable(True)
        rolo.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        miolo = QWidget()
        v = QVBoxLayout(miolo)
        miolo.setMaximumWidth(900 + 2 * estilo.MARGEM)  # em tela larga os campos não esticam demais
        v.setContentsMargins(estilo.MARGEM, estilo.MARGEM, estilo.MARGEM, estilo.MARGEM)
        v.setSpacing(16)
        v.addWidget(cabecalho("Minha empresa", "Dados de quem emite a nota. Preenchidos uma vez, valem para todas as notas."))

        # Certificado
        c1, l1 = cartao()
        l1.addWidget(rotulo("Certificado digital", "secao"))
        self.cert_situacao = aviso("", "atencao")
        l1.addWidget(self.cert_situacao)
        self.b_cert = botao("Cadastrar certificado", self.trocar_certificado, "principal")
        self.b_testar = botao("Testar a conexão com o governo", self.testar)
        l1.addLayout(fileira(self.b_cert, self.b_testar, None))
        self.teste_resultado = aviso("", "neutro")
        l1.addWidget(self.teste_resultado)
        v.addWidget(c1)

        # Empresa
        c2, l2 = cartao()
        l2.addWidget(rotulo("Dados da empresa", "secao"))
        self.documento = QLineEdit()
        self.documento.setPlaceholderText("CNPJ")
        self.documento.setFixedWidth(200)
        self.b_buscar = botao("Buscar dados do CNPJ", self._busca_cnpj)
        self.b_buscar.setToolTip("Consulta o cadastro público do CNPJ (BrasilAPI) e preenche nome, cidade e regime.")
        l2.addLayout(fileira(com_rotulo("CNPJ", self.documento), com_rotulo(" ", self.b_buscar), None))
        self.busca_situacao = texto_longo("")
        self.busca_situacao.hide()
        l2.addWidget(self.busca_situacao)
        self.nome = QLineEdit()
        l2.addWidget(com_rotulo("Nome ou razão social", self.nome))
        self.regime = combo()
        self.regime.addItem("MEI (Microempreendedor Individual)", dps.MEI)
        self.regime.addItem("Simples Nacional (microempresa ou empresa de pequeno porte)", dps.SIMPLES)
        self.cidade = CampoMunicipio()
        l2.addLayout(fileira(
            com_rotulo("Regime", self.regime, "O governo confere com o cadastro do Simples Nacional; se estiver diferente, recusa a nota."),
            com_rotulo("Cidade do cadastro do CNPJ", self.cidade),
        ))
        self.im = QLineEdit()
        self.fone = QLineEdit()
        self.email = QLineEdit()
        l2.addLayout(fileira(
            com_rotulo("Inscrição municipal (se tiver)", self.im), com_rotulo("Telefone (opcional)", self.fone),
            com_rotulo("E-mail (opcional)", self.email),
        ))
        v.addWidget(c2)

        # Simples Nacional
        self.c_simples, l3 = cartao()
        l3.addWidget(rotulo("Faturamento para o cálculo do Simples", "secao"))
        l3.addWidget(texto_longo(
            "Com a receita bruta dos últimos 12 meses o programa calcula a alíquota efetiva (LC 123/2006) e preenche "
            "o percentual de tributos na nota. A folha de salários só é usada nas atividades sujeitas ao fator R."
        ))
        self.rbt12 = CampoDinheiro()
        self.folha12 = CampoDinheiro()
        l3.addLayout(fileira(
            com_rotulo("Receita bruta dos últimos 12 meses (R$)", self.rbt12),
            com_rotulo("Folha de salários dos últimos 12 meses (R$)", self.folha12), None,
        ))
        self.simples_resultado = texto_longo("", "rotulo")
        l3.addWidget(self.simples_resultado)
        v.addWidget(self.c_simples)

        # Ambiente e numeração
        c4, l4 = cartao()
        l4.addWidget(rotulo("Ambiente e numeração", "secao"))
        self.ambiente = combo()
        self.ambiente.addItem("Teste (notas sem valor fiscal, para conferir se tudo funciona)", sefin.HOMOLOGACAO)
        self.ambiente.addItem("Produção (notas de verdade)", sefin.PRODUCAO)
        l4.addWidget(com_rotulo("Onde as notas são emitidas", self.ambiente))
        self.serie = QLineEdit()
        self.serie.setMaximumWidth(120)
        self.numero_inicial = QLineEdit()
        self.numero_inicial.setMaximumWidth(160)
        l4.addLayout(fileira(
            com_rotulo("Série", self.serie, "De 1 a 49999. Use outra série se já emite por outro programa, para os números não colidirem."),
            com_rotulo("Começar a numeração em", self.numero_inicial, "Só importa se você já emitiu com esta mesma série em outro programa."),
            None,
        ))
        self.b_avancado = botao("Mostrar opções técnicas", self._alterna_avancado, "link")
        l4.addWidget(self.b_avancado)
        self.avancado = QWidget()
        la = QVBoxLayout(self.avancado)
        la.setContentsMargins(0, 0, 0, 0)
        la.setSpacing(estilo.ESPACO)
        self.assinatura = combo()
        self.assinatura.addItem("SHA-256 (padrão)", "sha256")
        self.assinatura.addItem("SHA-1 (legado, só se o governo recusar a assinatura)", "sha1")
        la.addWidget(com_rotulo("Algoritmo da assinatura", self.assinatura))
        self.leiaute_r4 = QCheckBox("Enviar os campos novos do Simples Nacional (Release 4 da Nota Técnica 009)")
        self.leiaute_r4.setToolTip(
            "O governo marcou para 24/12/2026 a entrada de campos novos para empresas do Simples (atividade e "
            "regime de apuração do IBS/CBS). Ligue quando o governo passar a exigir esses campos."
        )
        la.addWidget(self.leiaute_r4)
        self.avancado.hide()
        l4.addWidget(self.avancado)
        v.addWidget(c4)

        self.erro = aviso("", "erro")
        v.addWidget(self.erro)
        self.b_salvar = botao("Salvar", self.salvar, "principal")
        v.addLayout(fileira(None, self.b_salvar))
        v.addStretch(1)
        rolo.setWidget(miolo)
        fora.addWidget(rolo)
        self.ocupado = Ocupado(self)

        self.documento.textEdited.connect(lambda _t: self.b_buscar.setEnabled(tipo_documento(self.documento.text()) == "CNPJ"))
        self.documento.editingFinished.connect(lambda: self.documento.setText(formata_documento(self.documento.text())))
        self.regime.currentIndexChanged.connect(lambda _i: self._regime_mudou())
        self.rbt12.mudou.connect(self._mostra_simples)
        self.folha12.mudou.connect(self._mostra_simples)
        self.carregar()

    # --- carregar ------------------------------------------------------------------------
    def carregar(self) -> None:
        em = self.banco.emitente() or dps.Emitente()
        self.documento.setText(formata_documento(em.documento))
        self.nome.setText(em.nome)
        self.regime.setCurrentIndex(max(0, self.regime.findData(em.regime)))
        self.cidade.definir(em.municipio)
        self.im.setText(em.inscricao_municipal)
        self.fone.setText(em.fone)
        self.email.setText(em.email)
        self.serie.setText(em.serie or "1")
        amb = self.banco.ambiente()
        self.ambiente.setCurrentIndex(max(0, self.ambiente.findData(amb)))
        self.numero_inicial.setText(str(self.banco.ler(f"numero_inicial_{amb}", 1)))
        rbt, folha = self.banco.ler("rbt12"), self.banco.ler("folha12")
        self.rbt12.definir(None if rbt is None else Decimal(rbt))
        self.folha12.definir(None if folha is None else Decimal(folha))
        self.assinatura.setCurrentIndex(max(0, self.assinatura.findData(self.emissor.perfil_assinatura())))
        self.leiaute_r4.setChecked(bool(self.banco.ler("leiaute_simples_r4", False)))
        self.b_buscar.setEnabled(tipo_documento(self.documento.text()) == "CNPJ")
        self._regime_mudou()
        self.mostra_certificado()

    def _regime_mudou(self) -> None:
        self.c_simples.setVisible(self.regime.currentData() == dps.SIMPLES)
        self._mostra_simples()

    def _alterna_avancado(self) -> None:
        self.avancado.setVisible(not self.avancado.isVisible())
        self.b_avancado.setText("Esconder opções técnicas" if self.avancado.isVisible() else "Mostrar opções técnicas")

    def _mostra_simples(self) -> None:
        rbt = self.rbt12.valor()
        if rbt is None:
            self.simples_resultado.setText("")
            return
        try:
            linhas = []
            for anexo in ("III", "IV", "V"):
                c = simples.calcular(anexo, rbt)
                iss = f", ISS de {formata_percentual(c.iss_efetivo)}" if c.iss_efetivo is not None else ""
                linhas.append(f"Anexo {anexo}: {c.faixa}ª faixa, alíquota efetiva de {formata_percentual(c.efetiva)}{iss}")
            folha = self.folha12.valor()
            r = simples.fator_r(folha, rbt) if folha is not None else None
            if r is not None:
                destino = "Anexo III" if r >= simples.FATOR_R_MINIMO else "Anexo V"
                linhas.append(f"Fator R: {formata_percentual(r * 100)} (atividades sujeitas ao fator R vão para o {destino})")
            if rbt > simples.SUBLIMITE:
                linhas.append("Acima de R$ 3.600.000,00 o ISS é recolhido fora do Simples: esta versão ainda não emite nesse caso.")
            self.simples_resultado.setText("\n".join(linhas))
        except simples.SimplesErro as e:
            self.simples_resultado.setText(str(e))

    def mostra_certificado(self) -> None:
        try:
            cert = self.emissor.certificado()
        except certificado.CertificadoErro as e:
            cadastrado = certificado.ha_guardado()
            muda_aviso(self.cert_situacao, str(e) if cadastrado else "Nenhum certificado cadastrado. Sem ele o governo não aceita a nota.", "erro" if cadastrado else "atencao")
            self.b_cert.setText("Cadastrar certificado")
            self._destaque_cert(True)
            self.b_testar.setEnabled(False)
            return
        dias = cert.dias_para_vencer()
        doc = formata_documento(cert.documento)
        base = f"{cert.titular}  ({'e-CNPJ' if cert.tipo == 'PJ' else 'e-CPF'} {doc})\nVálido até {cert.valido_ate:%d/%m/%Y}."
        if cert.vencido():
            muda_aviso(self.cert_situacao, base + " Certificado vencido: é preciso renovar para emitir.", "erro")
        elif dias <= 30:
            muda_aviso(self.cert_situacao, base + f" Vence em {dias} dias: providencie a renovação.", "atencao")
        else:
            muda_aviso(self.cert_situacao, base, "certo")
        self.b_cert.setText("Trocar certificado")
        self._destaque_cert(False)
        self.b_testar.setEnabled(True)

    def _destaque_cert(self, principal: bool) -> None:
        self.b_cert.setObjectName("principal" if principal else "")
        self.b_cert.style().unpolish(self.b_cert)
        self.b_cert.style().polish(self.b_cert)

    # --- ações -----------------------------------------------------------------------------
    def trocar_certificado(self) -> None:
        d = DialogoCertificado(self)
        if d.exec() != QDialog.Accepted:
            return
        self.emissor.trocar_certificado(d.cert)
        self.mostra_certificado()
        if d.cert.tipo == "PJ" and not self.documento.text().strip():
            self.documento.setText(formata_cnpj(d.cert.documento))
            self.b_buscar.setEnabled(True)
            if not self.nome.text().strip():
                self.nome.setText(d.cert.titular)
        self.mudou.emit()

    def _busca_cnpj(self) -> None:
        cnpj = self.documento.text()
        self._avisa_busca("Buscando os dados do CNPJ...")
        self.b_buscar.setEnabled(False)
        em_segundo_plano(self, lambda: consultas.empresa_do_cnpj(cnpj), self._chegou_cnpj, lambda _e: self._chegou_cnpj(None))

    def _avisa_busca(self, texto: str) -> None:
        self.busca_situacao.setText(texto)
        self.busca_situacao.setVisible(bool(texto))

    def _chegou_cnpj(self, e) -> None:
        self.b_buscar.setEnabled(tipo_documento(self.documento.text()) == "CNPJ")
        if e is None:
            self._avisa_busca("Não foi possível buscar agora. Preencha os dados à mão.")
            return
        self.nome.setText(e.nome)
        if e.endereco and e.endereco.municipio:
            self.cidade.definir(e.endereco.municipio)
        if e.email and not self.email.text().strip():
            self.email.setText(e.email)
        if e.fone and not self.fone.text().strip():
            self.fone.setText(e.fone)
        partes = [f"Situação no cadastro: {e.situacao}." if e.situacao else ""]
        if e.mei:
            self.regime.setCurrentIndex(self.regime.findData(dps.MEI))
            partes.append("O cadastro indica MEI.")
        elif e.simples:
            self.regime.setCurrentIndex(self.regime.findData(dps.SIMPLES))
            partes.append("O cadastro indica Simples Nacional.")
        elif e.simples is False:
            partes.append("O cadastro indica empresa fora do Simples: esta versão emite só para MEI e Simples Nacional.")
        self._avisa_busca(" ".join(p for p in partes if p))

    def _le(self) -> tuple[dps.Emitente, list[str]]:
        em = self.banco.emitente() or dps.Emitente()
        em.documento = formata_documento(self.documento.text().strip())
        em.nome = " ".join(self.nome.text().split())
        em.regime = self.regime.currentData()
        em.municipio = self.cidade.codigo()
        em.inscricao_municipal = self.im.text().strip()
        em.fone = self.fone.text().strip()
        em.email = self.email.text().strip()
        em.serie = self.serie.text().strip() or "1"
        falhas = []
        doc_ruim = tipo_documento(em.documento) != "CNPJ"
        marca_erro(self.documento, doc_ruim)
        if doc_ruim:
            falhas.append("Informe um CNPJ válido.")
        marca_erro(self.nome, not em.nome)
        if not em.nome:
            falhas.append("Informe o nome da empresa.")
        marca_erro(self.cidade, not em.municipio)
        if not em.municipio:
            falhas.append("Escolha a cidade na lista.")
        serie_ruim = not (em.serie.isdigit() and 1 <= int(em.serie) <= 49999)
        marca_erro(self.serie, serie_ruim)
        if serie_ruim:
            falhas.append("A série deve ficar entre 1 e 49999.")
        email_ruim = bool(em.email) and not valida_email(em.email)
        marca_erro(self.email, email_ruim)
        if email_ruim:
            falhas.append("O e-mail não parece válido.")
        inicial = self.numero_inicial.text().strip() or "1"
        inicial_ruim = not (inicial.isdigit() and int(inicial) >= 1)
        marca_erro(self.numero_inicial, inicial_ruim)
        if inicial_ruim:
            falhas.append("O número inicial deve ser 1 ou maior.")
        return em, falhas

    def salvar(self) -> bool:
        em, falhas = self._le()
        if falhas:
            muda_aviso(self.erro, " ".join(falhas), "erro")
            return False
        novo_amb = self.ambiente.currentData()
        if novo_amb == sefin.PRODUCAO and self.banco.ambiente() != sefin.PRODUCAO:
            if not perguntar(
                self, "Passar para produção",
                "Em produção as notas têm valor fiscal: geram imposto e só saem por cancelamento registrado no governo.\n\n"
                "Recomendado: antes, emitir uma nota no ambiente de teste e conferir o resultado.",
                "Passar para produção", "Continuar em teste",
            ):
                self.ambiente.setCurrentIndex(self.ambiente.findData(sefin.HOMOLOGACAO))
                return False
        muda_aviso(self.erro, "", "erro")
        self.banco.gravar_emitente(em)
        self.banco.gravar("ambiente", novo_amb)
        self.banco.gravar(f"numero_inicial_{novo_amb}", int(self.numero_inicial.text().strip() or "1"))
        if em.regime == dps.SIMPLES:
            rbt, folha = self.rbt12.valor(), self.folha12.valor()
            self.banco.gravar("rbt12", rbt)
            self.banco.gravar("folha12", folha)
        self.banco.gravar("assinatura", self.assinatura.currentData())
        self.banco.gravar("leiaute_simples_r4", self.leiaute_r4.isChecked())
        self.emissor._cliente = None
        self.mudou.emit()
        self.b_salvar.setText("Salvo")
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1800, lambda: self.b_salvar.setText("Salvar"))
        return True

    def testar(self) -> None:
        em, falhas = self._le()
        if not em.municipio:
            muda_aviso(self.teste_resultado, "Escolha a cidade da empresa antes de testar.", "atencao")
            return
        ambiente = self.ambiente.currentData()
        self.ocupado.mostrar("Testando a conexão com o governo")

        def faz():
            cli = sefin.Cliente(self.emissor.certificado(), ambiente, enderecos=self.banco.ler(f"enderecos_{ambiente}"))
            return cli.testar(em.municipio)

        em_segundo_plano(self, faz, self._teste_ok, self._teste_falhou)

    def _teste_ok(self, texto: str) -> None:
        self.ocupado.esconder()
        muda_aviso(self.teste_resultado, texto, "certo")

    def _teste_falhou(self, erro: str) -> None:
        self.ocupado.esconder()
        texto = erro.split(": ", 1)[-1]
        muda_aviso(self.teste_resultado, "O teste não passou. " + texto, "erro")
