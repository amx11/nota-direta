"""Tela: fluxo de uso e medição de alinhamento em várias resoluções.

Roda com a plataforma "offscreen" do Qt (sem abrir janela). As caixas de
mensagem são trocadas por registros, para nenhum teste parar esperando clique.
"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from decimal import Decimal

import pytest
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QScrollArea, QWidget

from notadireta import banco as B, consultas, dps as D
from notadireta.gui import componentes, janela as J, pagina_empresa, pagina_nota, pagina_notas, pagina_cadastros
from tests.conftest import CNPJ_TESTE

pytestmark = pytest.mark.gui
TAMANHOS = [(J.LARGURA_MINIMA, J.ALTURA_MINIMA), (1366, 768), (1920, 1080), (3840, 2160)]


@pytest.fixture(scope="session")
def app():
    return J.cria_aplicacao([])


@pytest.fixture(autouse=True)
def _sem_internet_e_sem_caixas(monkeypatch):
    monkeypatch.setattr(consultas, "INTERNET", False)
    avisos: list[tuple] = []
    for modulo in (componentes, pagina_nota, pagina_notas, pagina_empresa, pagina_cadastros):
        if hasattr(modulo, "informar"):
            monkeypatch.setattr(modulo, "informar", lambda *a, **k: avisos.append(a[1:]))
        if hasattr(modulo, "perguntar"):
            monkeypatch.setattr(modulo, "perguntar", lambda *a, **k: True)
    yield avisos


@pytest.fixture
def tela(app, emissor):
    emissor.banco.salvar_servico({"apelido": "Corte de cabelo", "codigo": "060101", "descricao": "Corte de cabelo masculino", "valor": "60.00"})
    emissor.banco.salvar_servico({"apelido": "Sistema sob encomenda", "codigo": "010101", "descricao": "Desenvolvimento de sistema"})
    w = J.Janela(emissor)
    w.show()
    app.processEvents()
    yield w
    for p in (w.p_nota, w.p_notas, w.p_empresa):
        componentes.esperar_tarefas(p)
    w.close()
    w.deleteLater()
    app.processEvents()


def _espera(app, pagina, limite=60.0):
    """Espera as tarefas em segundo plano da página terminarem e entregarem o resultado.

    Não depende de tempo fixo: com a máquina carregada a tarefa demora mais, e
    uma espera curta fazia o teste olhar a tela antes da resposta chegar.
    """
    fim = time.monotonic() + limite
    while getattr(pagina, "_tarefas", []) and time.monotonic() < fim:
        componentes.esperar_tarefas(pagina, 100)
        app.processEvents()
    assert not getattr(pagina, "_tarefas", []), "tarefa em segundo plano não terminou"
    for _ in range(5):
        app.processEvents()


def _preenche(p, valor="60", servico=1):
    p.servicos.setCurrentIndex(servico)
    p._escolheu_servico(servico)
    p.valor.definir(Decimal(valor))
    return p.conferir()


# --- fluxo ----------------------------------------------------------------------------

def test_primeira_abertura_vai_para_a_empresa(app, cert, governo):
    from notadireta import emissao as E, sefin as S

    em = E.Emissor(B.Banco(), cert, S.Cliente(cert, S.HOMOLOGACAO, transporte=governo))
    w = J.Janela(em)
    assert w.pilha.currentIndex() == 4 and w.grupo.button(4).isChecked()
    w.ir(0)
    assert w.p_nota.faixa_config.isVisibleTo(w.p_nota) and "dados da empresa" in w.p_nota.faixa_config.text()
    assert not w.p_nota.b_emitir.isEnabled()
    w.close()
    w.deleteLater()


def test_emitir_pela_tela(app, tela, governo):
    p = tela.p_nota
    assert tela.pilha.currentIndex() == 0
    assert not p.b_emitir.isEnabled()  # formulário vazio
    assert not p.r_pendencias.isVisibleTo(p)  # sem cobrança antes de o usuário começar
    assert _preenche(p) == []
    assert p.b_emitir.isEnabled() and p.r_valor.text() == "R$ 60,00"
    assert "MEI não destaca imposto" in p.r_tributos.text() and "R$ 81.000,00" in p.r_tributos.text()
    assert p.b_emitir.text() == "Emitir nota de teste"
    p.emitir()
    assert p.ocupado.isVisibleTo(p)  # indicador de processando enquanto envia
    _espera(app, p)
    assert not p.ocupado.isVisibleTo(p)
    assert p.pilha.currentIndex() == 1 and governo.envios == 1
    assert "Nota emitida (teste)" in p.res_titulo.findChild(QLabel, "titulo").text()
    assert "Chave de acesso:" in p.res_dados.text() and p.b_pdf.isVisibleTo(p)
    assert not p.b_corrigir.isVisibleTo(p)
    assert tela.p_notas.tabela.rowCount() == 1 and tela.p_notas.tabela.item(0, 5).text() == "Emitida"
    p.nova()
    assert p.pilha.currentIndex() == 0 and p.valor.text() == "" and p.id_registro is None


def test_recusa_volta_para_corrigir(app, tela, governo):
    p = tela.p_nota
    _preenche(p)
    governo.falha = "rejeita"
    p.emitir()
    _espera(app, p)
    assert p.pilha.currentIndex() == 1 and p.b_corrigir.isVisibleTo(p) and not p.b_pdf.isVisibleTo(p)
    assert "E0160" in p.res_motivos.text()
    assert "O que fazer" in p.res_motivos.text() and "Minha empresa" in p.res_motivos.text()  # erro explica com ajuda
    ident = p.id_registro
    p._corrigir()
    assert p.pilha.currentIndex() == 0 and p.valor.valor() == Decimal("60.00")
    p.emitir()
    _espera(app, p)
    assert p.id_registro == ident and tela.banco.nota(ident)["situacao"] == B.AUTORIZADA
    assert len(tela.banco.notas()) == 1


def test_sem_resposta_oferece_conferir(app, tela, governo):
    p = tela.p_nota
    _preenche(p)
    governo.falha = "cai_depois"
    p.emitir()
    _espera(app, p)
    assert p.b_conferir.isVisibleTo(p) and "Sem resposta" in p.res_titulo.findChild(QLabel, "titulo").text()
    p._conferir_governo()
    _espera(app, p)
    assert governo.envios == 1 and "Nota emitida" in p.res_titulo.findChild(QLabel, "titulo").text()


def test_servico_com_imposto_no_destino_pede_endereco(app, tela):
    p = tela.p_nota
    problemas = _preenche(p, "500", servico=2)  # 01.01: IBS/CBS na cidade do cliente
    assert any("Identifique o cliente" in x.texto for x in problemas)
    assert not p.b_emitir.isEnabled() and p.cliente.extras.isVisibleTo(p)
    assert "precisa do cliente identificado" in p.motivo_cliente.text()
    assert "Falta para emitir" in p.r_pendencias.text()
    p.cliente.documento.setText("529.982.247-25")
    p.cliente.nome.setText("Maria Aparecida Souza")
    p.cliente.endereco.definir(D.Endereco("90010000", "Rua dos Andradas", "100", "", "Centro Histórico", "4314902"))
    assert D.impeditivos(p.conferir()) == [] and p.b_emitir.isEnabled()
    nota = p.nota_da_tela()
    assert nota.tomador.endereco.municipio == "4314902" and nota.trib.ind_op == "100301"


def test_consumidor_sem_cpf(app, tela):
    p = tela.p_nota
    _preenche(p)
    p.cliente.documento.setText("123")
    assert any("Cliente" in x.campo for x in p.conferir())
    p.sem_cliente.setChecked(True)
    assert p.conferir() == [] and not p.nota_da_tela().tomador.identificado()
    assert not p.cliente.isEnabled()


def test_simples_mostra_aliquota_e_retencao(app, tela):
    em = tela.banco.emitente()
    em.regime = D.SIMPLES
    tela.banco.gravar_emitente(em)
    tela.banco.gravar("rbt12", Decimal("500000"))
    tela.p_nota.atualizar_configuracao()
    p = tela.p_nota
    _preenche(p, "1000")
    assert "Anexo III" in p.r_tributos.text() and "9,97 %" in p.r_tributos.text() and "R$ 99,70" in p.r_tributos.text()
    p._alterna_mais()
    assert p.iss_retido.isVisibleTo(p)
    p.iss_retido.setChecked(True)
    p.cliente.documento.setText("11.444.777/0001-61")
    p.cliente.nome.setText("Cliente de Teste S.A.")
    p.cliente.endereco.definir(D.Endereco("90010000", "Rua dos Andradas", "100", "", "Centro", "4314902"))
    assert D.impeditivos(p.conferir()) == []
    assert "ISS retido pelo cliente (3,24 %): R$ 32,40" in p.r_tributos.text()
    assert p.r_liquido.isVisibleTo(p) and p.r_liquido.text() == "R$ 967,60"


def test_mei_nao_ve_campos_do_simples(app, tela):
    p = tela.p_nota
    p._alterna_mais()
    assert not p.iss_retido.isVisibleTo(p) and not p.ret_irrf.isVisibleTo(p) and p.desconto.isVisibleTo(p)


def test_rascunho_copia_e_cancelamento_pela_lista(app, tela, governo, _sem_internet_e_sem_caixas):
    p, lista = tela.p_nota, tela.p_notas
    _preenche(p)
    p.salvar_rascunho()
    assert tela.banco.notas()[0]["situacao"] == B.RASCUNHO and governo.envios == 0
    tela.ir(1)
    lista.tabela.selectRow(0)
    assert lista.b_corrigir.isVisibleTo(lista) and lista.b_apagar.isVisibleTo(lista) and not lista.b_pdf.isVisibleTo(lista)
    lista.corrigir()
    assert tela.pilha.currentIndex() == 0 and p.valor.valor() == Decimal("60.00")
    p.emitir()
    _espera(app, p)
    tela.ir(1)
    lista.tabela.selectRow(0)
    assert lista.b_pdf.isVisibleTo(lista) and lista.b_cancelar.isVisibleTo(lista) and not lista.b_apagar.isVisibleTo(lista)
    lista.copiar()
    assert p.id_registro is None and p.codigo == "060101" and p.valor.valor() == Decimal("60.00")
    r = tela.emissor.cancelar(tela.banco.notas()[0]["id"], "1", "Valor digitado errado na emissão")
    lista._voltou(r)
    lista.tabela.selectRow(0)
    assert lista.tabela.item(0, 5).text() == "Cancelada" and not lista.b_cancelar.isVisibleTo(lista)


def test_minha_empresa_salva_e_avisa_producao(app, tela):
    e = tela.p_empresa
    tela.ir(4)
    assert "EMPRESA DE TESTE LTDA" in e.cert_situacao.text() and e.b_cert.text() == "Trocar certificado"
    e.documento.setText("123")
    assert not e.salvar() and "CNPJ válido" in e.erro.text()
    e.documento.setText(CNPJ_TESTE)
    e.nome.setText("Salão Bela Vista Ltda")
    e.regime.setCurrentIndex(e.regime.findData(D.SIMPLES))
    assert e.c_simples.isVisibleTo(e)
    e.rbt12.definir(Decimal("500000"))
    assert "Anexo III: 3ª faixa, alíquota efetiva de 9,97 %" in e.simples_resultado.text()
    e.ambiente.setCurrentIndex(e.ambiente.findData("1"))
    assert e.salvar()
    assert tela.banco.ambiente() == "1" and tela.banco.emitente().regime == D.SIMPLES
    assert tela.banco.ler("rbt12") == Decimal("500000.00")
    assert tela.p_nota.b_emitir.text() == "Emitir nota" and tela.p_nota.selo.text() == "PRODUÇÃO"
    assert "Produção" in tela.rodape.text()


def test_cadastro_de_servico_pela_lista_nacional(app, tela):
    d = pagina_cadastros.DialogoServico(tela, "cabelo")
    assert d.lista.count() == 1 and d.b_ok.isEnabled()
    d._aceita()
    assert d.codigo == "060101"
    s = pagina_cadastros.DialogoServicoSalvo(tela, {"codigo": "140101"})
    assert s.nbs.count() > 5 and s.onde.count() == 2
    s._salva()
    assert "nome" in s.erro.text()
    s.apelido.setText("Conserto de computador")
    s._salva()
    assert s.dados["codigo"] == "140101" and s.dados["ind_op"] == "050101" and len(s.dados["nbs"]) == 9


def test_cidade_com_busca(app):
    c = componentes.CampoMunicipio()
    c.setText("porto aleg")
    c._procura("porto aleg")
    assert "Porto Alegre - RS" in c._modelo.stringList()
    c.setText("Porto Alegre - RS")
    c._confere()
    assert c.codigo() == "4314902"
    c.setText("cidade que nao existe")
    c._procura("cidade que nao existe")
    c._confere()
    assert c.codigo() == ""


# --- alinhamento medido ------------------------------------------------------------------

def _fora_ou_cortado(pagina: QWidget) -> list[str]:
    """Widgets visíveis que passam da área visível na horizontal ou cujo texto não cabe."""
    falhas = []
    for w in pagina.findChildren(QWidget):
        if not w.isVisibleTo(pagina) or w.width() == 0:
            continue
        if w.objectName().startswith("qt_") or isinstance(w.parentWidget(), (QLineEdit,)):
            continue
        # área que limita o widget: o visor da rolagem mais próxima, ou a página
        limite, pai = pagina, w.parentWidget()
        while pai is not None and pai is not pagina:
            if isinstance(pai.parentWidget(), QScrollArea) and pai is pai.parentWidget().viewport():
                limite = pai
                break
            pai = pai.parentWidget()
        if limite is not pagina and not limite.isAncestorOf(w):
            continue
        esq = w.mapTo(limite, w.rect().topLeft()).x()
        dir_ = esq + w.width()
        nome = f"{type(w).__name__}({(w.text() if hasattr(w, 'text') and callable(w.text) else w.objectName())!r:.40})"
        if esq < -1 or dir_ > limite.width() + 1:
            falhas.append(f"fora da área: {nome} x={esq}..{dir_} limite={limite.width()}")
        if isinstance(w, QAbstractButton) and w.text() and w.width() < w.sizeHint().width() - 2:
            falhas.append(f"botão cortado: {nome} {w.width()} < {w.sizeHint().width()}")
        if isinstance(w, QLineEdit) and w.text() and w.fontMetrics().horizontalAdvance(w.displayText()) + 22 > w.width():
            falhas.append(f"conteúdo cortado: {nome} largura {w.width()}")
        if isinstance(w, QComboBox) and not w.property("abrevia") and w.currentText() and w.fontMetrics().horizontalAdvance(w.currentText()) + 44 > w.width():
            falhas.append(f"escolha cortada: QComboBox({w.currentText()!r:.40}) largura {w.width()}")
        if isinstance(w, QLabel) and w.text() and not w.wordWrap() and w.width() < w.sizeHint().width() - 2:
            falhas.append(f"texto cortado: {nome} {w.width()} < {w.sizeHint().width()}")
    return falhas


@pytest.mark.parametrize("largura,altura", TAMANHOS)
def test_nada_cortado_nem_fora_da_tela(app, tela, governo, largura, altura):
    p = tela.p_nota
    tela.resize(largura, altura)
    cenarios = []
    _preenche(p, "500", servico=2)  # pior caso: endereço do cliente e pendências à mostra
    p._alterna_mais()
    cenarios.append((0, "nota com tudo aberto"))
    for indice, nome in cenarios + [(1, "notas"), (2, "clientes"), (3, "serviços"), (4, "empresa")]:
        tela.ir(indice)
        for _ in range(4):
            app.processEvents()
        falhas = _fora_ou_cortado(tela.pilha.currentWidget())
        assert falhas == [], f"{nome} em {largura}x{altura}:\n" + "\n".join(falhas)
    # resultado e recusa também
    p.cliente.documento.setText("529.982.247-25")
    p.cliente.nome.setText("Maria Aparecida Souza")
    p.cliente.endereco.definir(D.Endereco("90010000", "Rua dos Andradas", "100", "", "Centro Histórico", "4314902"))
    p.mostrar_resultado(tela.emissor.emitir(p.nota_da_tela()))
    tela.ir(0)
    app.processEvents()
    assert _fora_ou_cortado(p) == []


@pytest.mark.parametrize("largura,altura", TAMANHOS)
def test_margens_e_colunas_alinhadas(app, tela, largura, altura):
    """Cartões do formulário com a mesma margem esquerda e a mesma largura; resumo sem encostar na borda."""
    p = tela.p_nota
    tela.resize(largura, altura)
    _preenche(p)
    for _ in range(4):
        app.processEvents()
    form = p.pilha.widget(0)
    cartoes = [c for c in form.findChildren(QWidget, "cartao") if c.isVisibleTo(form)]
    resumo = next(c for c in cartoes if c.width() == pagina_nota.LARGURA_RESUMO)
    blocos = [c for c in cartoes if c is not resumo]
    assert len(blocos) == 3
    esquerdas = {c.mapTo(form, c.rect().topLeft()).x() for c in blocos}
    larguras = {c.width() for c in blocos}
    assert len(esquerdas) == 1 and len(larguras) == 1, (esquerdas, larguras)
    assert esquerdas.pop() == 24
    direita_resumo = resumo.mapTo(form, resumo.rect().topLeft()).x() + resumo.width()
    assert form.width() - direita_resumo >= 24  # nada encostado na borda
    assert blocos[0].width() <= 900
    topo = {form.findChild(QLabel, "titulo").mapTo(form, form.findChild(QLabel, "titulo").rect().topLeft()).y(), resumo.mapTo(form, resumo.rect().topLeft()).y()}
    assert max(topo) - min(topo) <= 4  # título e resumo começam na mesma altura
