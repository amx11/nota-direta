"""Monta a versão do navegador (demonstração) na pasta web/saida.

Uso: python ferramentas/publicar_web.py [pasta_de_saida]

A pasta gerada é um site estático: a tela do aplicativo, o Web Worker que
carrega o Python (Pyodide) e o núcleo do programa em nucleo.zip. Serve em
qualquer hospedagem de arquivos; no projeto vai para o ramo gh-pages
(GitHub Pages). Para conferir no computador:

    python ferramentas/publicar_web.py
    python -m http.server 8770 --directory web/saida
"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TELA = RAIZ / "android" / "app" / "src" / "main" / "assets" / "tela"
WEB = RAIZ / "web"
NUCLEO = RAIZ / "notadireta"
PIL_SUBSTITUTO = RAIZ / "android" / "app" / "src" / "main" / "python" / "PIL"
FORA = ("gui", "__pycache__", "__main__.py", "icone.ico", "icone.png")


def montar(saida: Path) -> None:
    saida.mkdir(parents=True, exist_ok=True)
    for antigo in saida.iterdir():
        if antigo.name == ".git":
            continue  # a pasta pode ser a cópia de trabalho do ramo gh-pages
        shutil.rmtree(antigo) if antigo.is_dir() else antigo.unlink()
    for nome in ("app.css", "app.js", "Archivo.ttf", "Archivo-OFL.txt"):
        shutil.copy2(TELA / nome, saida / nome)
    for nome in ("web.js", "trabalhador.js"):
        shutil.copy2(WEB / nome, saida / nome)
    pagina = (TELA / "index.html").read_text(encoding="utf-8")
    marca = '<script src="app.js"></script>'
    if marca not in pagina:
        raise SystemExit("index.html mudou: não achei onde incluir web.js")
    (saida / "index.html").write_text(pagina.replace(marca, '<script src="web.js"></script>\n' + marca), encoding="utf-8")
    (saida / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copy2(NUCLEO / "dados" / "icone.png", saida / "icone.png")
    with zipfile.ZipFile(saida / "nucleo.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for arq in sorted(NUCLEO.rglob("*")):
            if arq.is_file() and not any(parte in FORA for parte in arq.relative_to(RAIZ).parts):
                z.write(arq, arq.relative_to(RAIZ).as_posix())
        for arq in sorted(PIL_SUBSTITUTO.glob("*.py")):
            z.write(arq, f"PIL/{arq.name}")
        z.write(WEB / "inicio_web.py", "inicio_web.py")
    tamanho = sum(a.stat().st_size for a in saida.rglob("*") if a.is_file() and ".git" not in a.parts)
    print(f"Site montado em {saida} ({tamanho // 1024} KB)")


if __name__ == "__main__":
    montar(Path(sys.argv[1]) if len(sys.argv) > 1 else WEB / "saida")
