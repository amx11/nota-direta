"""Substituto mínimo do Pillow, só para o aplicativo Android.

A biblioteca de PDF (reportlab) importa PIL ao carregar, mas o aplicativo não
usa nenhuma função dele: a única imagem do DANFSe é um JPEG, que o reportlab
embute sozinho. O Pillow de verdade depende de bibliotecas nativas que não
carregam em aparelhos com página de memória de 16 KB.
"""
__version__ = "0"
