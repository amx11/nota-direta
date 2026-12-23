"""Cores, medidas e folha de estilo da tela.

Medidas em múltiplos de 4 px. Uma cor de destaque (verde-petróleo) para a ação
principal; vermelho e âmbar só para estado (recusa, atenção, ambiente de teste).
"""
from __future__ import annotations

FUNDO = "#F4F6F5"
PAINEL = "#FFFFFF"
LATERAL = "#12312D"
LATERAL_TEXTO = "#C9D8D4"
LATERAL_ATIVO = "#1E4A44"
TINTA = "#16211F"
TINTA_FRACA = "#5C6B68"
BORDA = "#D5DCDA"
DESTAQUE = "#0F766E"
DESTAQUE_ESCURO = "#0B5C56"
DESTAQUE_CLARO = "#E3F2EF"
ERRO = "#B42318"
ERRO_FUNDO = "#FDECEA"
ATENCAO = "#8A5A00"
ATENCAO_FUNDO = "#FFF4D6"
CERTO = "#146C43"
CERTO_FUNDO = "#E4F4EA"

MARGEM = 24
ESPACO = 12
ALTURA_CAMPO = 36
LARGURA_LATERAL = 208

FOLHA = f"""
* {{ font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif; font-size: 10pt; color: {TINTA}; }}
QMainWindow, QDialog, #pagina {{ background: {FUNDO}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

#lateral {{ background: {LATERAL}; }}
#lateral QLabel#marca {{ color: #FFFFFF; font-size: 13pt; font-weight: 600; padding: 20px 20px 4px 20px; }}
#lateral QLabel#submarca {{ color: {LATERAL_TEXTO}; font-size: 8pt; padding: 0 20px 16px 20px; }}
#lateral QPushButton {{
    text-align: left; padding: 10px 20px; border: none; border-left: 3px solid transparent;
    color: {LATERAL_TEXTO}; background: transparent; font-size: 10pt; min-height: 20px; border-radius: 0;
}}
#lateral QPushButton:hover {{ background: {LATERAL_ATIVO}; color: #FFFFFF; }}
#lateral QPushButton:checked {{ background: {LATERAL_ATIVO}; color: #FFFFFF; border-left: 3px solid #5FD0C2; font-weight: 600; }}
#lateral QLabel#rodape {{ color: {LATERAL_TEXTO}; font-size: 8pt; padding: 12px 20px 16px 20px; }}

QLabel#titulo {{ font-size: 16pt; font-weight: 600; }}
QLabel#subtitulo {{ color: {TINTA_FRACA}; }}
QLabel#secao {{ font-size: 11pt; font-weight: 600; }}
QLabel#rotulo {{ color: {TINTA_FRACA}; font-size: 9pt; }}
QLabel#fraco {{ color: {TINTA_FRACA}; font-size: 9pt; }}
QLabel#valor_grande {{ font-size: 20pt; font-weight: 600; }}
QLabel#numero {{ font-size: 13pt; font-weight: 600; }}

QFrame#cartao {{ background: {PAINEL}; border: 1px solid {BORDA}; border-radius: 8px; }}
QFrame#linha {{ background: {BORDA}; max-height: 1px; min-height: 1px; border: none; }}

QLineEdit, QPlainTextEdit, QComboBox, QDateEdit {{
    background: {PAINEL}; border: 1px solid {BORDA}; border-radius: 6px; padding: 6px 10px;
    selection-background-color: {DESTAQUE}; selection-color: #FFFFFF; min-height: 20px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDateEdit:focus {{ border: 1px solid {DESTAQUE}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {{ background: #EEF1F0; color: {TINTA_FRACA}; }}
QLineEdit[erro="true"], QPlainTextEdit[erro="true"], QComboBox[erro="true"] {{ border: 1px solid {ERRO}; background: {ERRO_FUNDO}; }}
QLineEdit#dinheiro {{ font-size: 16pt; font-weight: 600; padding: 8px 12px; }}
QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {PAINEL}; border: 1px solid {BORDA}; selection-background-color: {DESTAQUE_CLARO}; selection-color: {TINTA}; outline: none; }}

QPushButton {{
    background: {PAINEL}; border: 1px solid {BORDA}; border-radius: 6px; padding: 7px 14px; min-height: 20px;
}}
QPushButton:hover {{ border-color: {DESTAQUE}; color: {DESTAQUE_ESCURO}; }}
QPushButton:disabled {{ color: #9AA6A3; background: #EEF1F0; border-color: {BORDA}; }}
QPushButton#principal {{ background: {DESTAQUE}; border: 1px solid {DESTAQUE}; color: #FFFFFF; font-weight: 600; padding: 10px 20px; font-size: 11pt; }}
QPushButton#principal:hover {{ background: {DESTAQUE_ESCURO}; color: #FFFFFF; }}
QPushButton#principal:disabled {{ background: #9CC7C2; border-color: #9CC7C2; color: #FFFFFF; }}
QPushButton#perigo {{ color: {ERRO}; }}
QPushButton#perigo:hover {{ border-color: {ERRO}; color: {ERRO}; }}
QPushButton#link {{ border: none; background: transparent; color: {DESTAQUE_ESCURO}; padding: 4px 0; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}

QCheckBox, QRadioButton {{ spacing: 8px; }}

QTableWidget {{ background: {PAINEL}; border: 1px solid {BORDA}; border-radius: 8px; gridline-color: transparent; outline: none; }}
QTableWidget::item {{ padding: 6px 10px; border-bottom: 1px solid #EDF0EF; }}
QTableWidget::item:selected {{ background: {DESTAQUE_CLARO}; color: {TINTA}; }}
QHeaderView::section {{ background: #F8FAF9; border: none; border-bottom: 1px solid {BORDA}; padding: 8px 10px; font-weight: 600; color: {TINTA_FRACA}; }}
QTableCornerButton::section {{ background: #F8FAF9; border: none; }}

QListWidget {{ background: {PAINEL}; border: 1px solid {BORDA}; border-radius: 6px; outline: none; }}
QListWidget::item {{ padding: 8px 10px; border-bottom: 1px solid #EDF0EF; }}
QListWidget::item:selected {{ background: {DESTAQUE_CLARO}; color: {TINTA}; }}

QLabel#selo_teste {{ background: {ATENCAO_FUNDO}; color: {ATENCAO}; border-radius: 10px; padding: 3px 10px; font-size: 8pt; font-weight: 600; }}
QLabel#selo_producao {{ background: {CERTO_FUNDO}; color: {CERTO}; border-radius: 10px; padding: 3px 10px; font-size: 8pt; font-weight: 600; }}
QLabel#aviso_erro {{ background: {ERRO_FUNDO}; color: {ERRO}; border-radius: 6px; padding: 10px 12px; }}
QLabel#aviso_atencao {{ background: {ATENCAO_FUNDO}; color: {ATENCAO}; border-radius: 6px; padding: 10px 12px; }}
QLabel#aviso_certo {{ background: {CERTO_FUNDO}; color: {CERTO}; border-radius: 6px; padding: 10px 12px; }}
QLabel#aviso_neutro {{ background: {DESTAQUE_CLARO}; color: {DESTAQUE_ESCURO}; border-radius: 6px; padding: 10px 12px; }}

QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #D3DAD8; border-radius: 4px; min-height: 32px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #C3CCC9; border-radius: 4px; min-width: 32px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {TINTA}; color: #FFFFFF; border: none; padding: 6px 8px; }}
"""
