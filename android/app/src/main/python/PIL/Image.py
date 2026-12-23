"""Ver PIL/__init__.py: existe só para satisfazer a importação do reportlab."""


def open(*_a, **_k):
    raise OSError("Abertura de imagem não disponível neste aplicativo: use JPEG pelo caminho do arquivo.")
