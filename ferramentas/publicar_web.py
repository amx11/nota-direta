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
    for nome in ("app.css", "app.js", "marca.svg", "Archivo.ttf", "Archivo-OFL.txt"):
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
        z.write(WEB / "inicio_conta.py", "inicio_conta.py")
        z.write(WEB / "inicio_ios.py", "inicio_ios.py")
    carimba(saida)
    tamanho = sum(a.stat().st_size for a in saida.rglob("*") if a.is_file() and ".git" not in a.parts)
    print(f"Site montado em {saida} ({tamanho // 1024} KB)")


def carimba(saida: Path) -> None:
    """Põe um carimbo de versão no endereço de cada arquivo, para o navegador não
    mostrar a versão antiga guardada (o GitHub Pages manda guardar por 10 minutos).

    O carimbo sai do conteúdo: muda quando qualquer arquivo muda. A página ainda
    confere `versao.txt` ao abrir e se recarrega uma vez quando há versão mais nova.
    """
    import hashlib

    nomes = ("app.css", "app.js", "web.js", "trabalhador.js", "nucleo.zip", "Archivo.ttf", "marca.svg", "icone.png")
    resumo = hashlib.sha256()
    for nome in nomes:
        resumo.update((saida / nome).read_bytes())
    carimbo = resumo.hexdigest()[:10]

    def troca(nome: str, pares: list[tuple[str, str]]) -> None:
        texto = (saida / nome).read_text(encoding="utf-8")
        for de, para in pares:
            if texto.count(de) != 1:
                raise SystemExit(f"{nome} mudou: esperava uma ocorrência de {de!r}")
            texto = texto.replace(de, para)
        (saida / nome).write_text(texto, encoding="utf-8", newline="\n")

    confere = (
        '<script>(function () { var minha = "%s"; '
        'fetch("versao.txt?" + Date.now(), { cache: "no-store" }).then(function (r) { return r.ok ? r.text() : minha; })'
        '.then(function (nova) { nova = nova.trim(); if (nova && nova !== minha && sessionStorage.getItem("recarregou") !== nova) '
        '{ sessionStorage.setItem("recarregou", nova); location.reload(); } }).catch(function () {}); })();</script>\n' % carimbo
    )
    troca("index.html", [
        ('href="app.css"', f'href="app.css?v={carimbo}"'),
        ("<title>", f'<link rel="icon" type="image/png" href="icone.png?v={carimbo}">\n<title>'),
        ('<script src="web.js"></script>', confere + f'<script src="web.js?v={carimbo}"></script>'),
        ('<script src="app.js"></script>', f'<script src="app.js?v={carimbo}"></script>'),
    ])
    troca("web.js", [('"trabalhador.js"', f'"trabalhador.js?v={carimbo}"')])
    troca("trabalhador.js", [('fetch("nucleo.zip")', f'fetch("nucleo.zip?v={carimbo}")')])
    troca("app.css", [('url("Archivo.ttf")', f'url("Archivo.ttf?v={carimbo}")'), ('url("marca.svg")', f'url("marca.svg?v={carimbo}")')])
    (saida / "versao.txt").write_text(carimbo + "\n", encoding="utf-8")


if __name__ == "__main__":
    montar(Path(sys.argv[1]) if len(sys.argv) > 1 else WEB / "saida")
