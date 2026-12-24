"""Gera a marca do Nota Direta em todos os formatos, a partir de uma geometria só.

O símbolo é uma folha de nota (canto dobrado) com a letra N desenhada num traço
contínuo que termina em seta para cima: a nota que sai direto.

Uso: python ferramentas/gerar_marca.py
Saída: docs/marca (SVG e PNG), o ícone do programa, o ícone do Android e a
marca usada na tela (android/app/src/main/assets/tela/marca.svg).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
TELA = RAIZ / "android" / "app" / "src" / "main" / "assets" / "tela"
RES = RAIZ / "android" / "app" / "src" / "main" / "res"
MARCA = RAIZ / "docs" / "marca"
FONTE = TELA / "Archivo.ttf"

TINTA = "#0F1F33"
CORES = ("#8ED4FA", "#7FE3D6", "#B4F0C8")   # azul, água, verde: as mesmas do botão principal
FUNDO = "#EEF6FA"

# Geometria num quadro de 512: folha com canto dobrado e o N com seta.
X0, Y0, X1, Y1, R, DOBRA = 84, 44, 428, 468, 56, 104
TRACO = 46
N = [(156, 372), (156, 200), (332, 372), (332, 214)]
SETA = [(298, 248), (332, 214), (366, 248)]   # asas curtas: não encostam na diagonal do N
DOBRA_COR = "#E3F4FB"


def caminho_folha() -> str:
    return (f"M{X0 + R},{Y0} H{X1 - DOBRA} L{X1},{Y0 + DOBRA} V{Y1 - R} A{R},{R} 0 0 1 {X1 - R},{Y1} "
            f"H{X0 + R} A{R},{R} 0 0 1 {X0},{Y1 - R} V{Y0 + R} A{R},{R} 0 0 1 {X0 + R},{Y0} Z")


def simbolo_svg(tinta: str = TINTA, uma_cor: bool = False) -> str:
    pontos = lambda ps: " ".join(f"{x},{y}" for x, y in ps)
    folha = f'<path d="{caminho_folha()}" fill="{"none" if uma_cor else "url(#luz)"}"' + (f' stroke="{tinta}" stroke-width="20"' if uma_cor else "") + "/>"
    dobra = "" if uma_cor else f'<path d="M{X1 - DOBRA},{Y0} L{X1},{Y0 + DOBRA} H{X1 - DOBRA + 18} A18,18 0 0 1 {X1 - DOBRA},{Y0 + DOBRA - 18} Z" fill="{DOBRA_COR}"/>'
    grad = "" if uma_cor else (f'<defs><linearGradient id="luz" x1="{X0}" y1="{Y0}" x2="{X1}" y2="{Y1}" gradientUnits="userSpaceOnUse">'
                               f'<stop offset="0" stop-color="{CORES[0]}"/><stop offset=".52" stop-color="{CORES[1]}"/><stop offset="1" stop-color="{CORES[2]}"/></linearGradient></defs>')
    traco = f'fill="none" stroke="{tinta}" stroke-width="{TRACO}" stroke-linecap="round" stroke-linejoin="round"'
    return f'{grad}{folha}{dobra}<polyline points="{pontos(N)}" {traco}/><polyline points="{pontos(SETA)}" {traco}/>'


def nome_em_caminhos(texto: str, altura: float) -> tuple[str, float]:
    """O nome em curvas (peso 800 da Archivo), para o SVG não depender da fonte instalada."""
    fonte = instancer.instantiateVariableFont(TTFont(FONTE), {"wght": 800, "wdth": 100})
    glifos, mapa, upm = fonte.getGlyphSet(), fonte.getBestCmap(), fonte["head"].unitsPerEm
    alto = fonte["OS/2"].sCapHeight or 700
    escala, x, partes = altura / alto, 0.0, []
    for letra in texto:
        g = glifos[mapa[ord(letra)]]
        pena = SVGPathPen(glifos)
        g.draw(TransformPen(pena, (escala, 0, 0, -escala, x, altura)))
        partes.append(pena.getCommands())
        x += (g.width - 6) * escala           # um pouco mais fechado que o padrão da fonte
    return " ".join(p for p in partes if p), x


def svg(largura: float, altura: float, corpo: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {largura:g} {altura:g}" width="{largura:g}" height="{altura:g}">{corpo}</svg>\n'


def logo_svg(tinta: str = TINTA, uma_cor: bool = False) -> str:
    letras, largura = nome_em_caminhos("Nota Direta", 150)
    return svg(470 + largura + 30, 512, simbolo_svg(tinta, uma_cor) + f'<path transform="translate(470 181)" d="{letras}" fill="{tinta}"/>')


# --- PNG: o mesmo desenho, pintado com suavização 4x ------------------------------------
def _cor(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def simbolo_png(lado: int, escala: float = 1.0, fundo: str | None = None, raio_fundo: float = 0.0) -> Image.Image:
    """Símbolo centrado num quadrado. `escala` encolhe o desenho; `fundo` pinta um azulejo atrás."""
    k = 4
    L = lado * k
    f = L / 512 * escala
    dx = dy = (L - 512 * f) / 2
    P = lambda x, y: (dx + x * f, dy + y * f)
    img = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    if fundo:
        ImageDraw.Draw(img).rounded_rectangle((0, 0, L - 1, L - 1), radius=raio_fundo * L, fill=_cor(fundo) + (255,))
    mascara = Image.new("L", (L, L), 0)
    d = ImageDraw.Draw(mascara)
    d.rounded_rectangle((*P(X0, Y0), *P(X1, Y1)), radius=R * f, fill=255)
    d.polygon([P(X1 - DOBRA, Y0 - 2), P(X1 + 2, Y0 - 2), P(X1 + 2, Y0 + DOBRA)], fill=0)
    yy, xx = np.mgrid[0:L, 0:L]
    t = np.clip(((xx - P(X0, Y0)[0]) + (yy - P(X0, Y0)[1])) / ((X1 - X0 + Y1 - Y0) * f), 0, 1)[..., None]
    a, b, c = (np.array(_cor(x), float) for x in CORES)
    cor = np.where(t < .52, a + (b - a) * (t / .52), b + (c - b) * ((t - .52) / .48))
    luz = Image.fromarray(np.dstack([cor, np.full((L, L), 255.0)]).astype("uint8"), "RGBA")
    img.paste(luz, (0, 0), mascara)
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon([P(X1 - DOBRA, Y0), P(X1, Y0 + DOBRA), P(X1 - DOBRA, Y0 + DOBRA)], fill=_cor(DOBRA_COR) + (255,))
    for linha in (N, SETA):
        pts = [P(x, y) for x, y in linha]
        d.line(pts, fill=_cor(TINTA) + (255,), width=round(TRACO * f), joint="curve")
        for x, y in pts:
            r = TRACO * f / 2
            d.ellipse((x - r, y - r, x + r, y + r), fill=_cor(TINTA) + (255,))
    return img.resize((lado, lado), Image.LANCZOS)


def logo_png(altura: int) -> Image.Image:
    simbolo = simbolo_png(altura)
    fonte = ImageFont.truetype(str(FONTE), round(altura * .40))
    fonte.set_variation_by_axes([800, 100])
    caixa = fonte.getbbox("Nota Direta")
    img = Image.new("RGBA", (round(altura * .94) + caixa[2] + round(altura * .08), altura), (0, 0, 0, 0))
    img.paste(simbolo, (0, 0), simbolo)
    ImageDraw.Draw(img).text((round(altura * .94), altura / 2), "Nota Direta", font=fonte, fill=_cor(TINTA) + (255,), anchor="lm")
    return img


def gerar() -> None:
    MARCA.mkdir(parents=True, exist_ok=True)
    (MARCA / "simbolo.svg").write_text(svg(512, 512, simbolo_svg()), encoding="utf-8")
    (MARCA / "simbolo-uma-cor.svg").write_text(svg(512, 512, simbolo_svg(uma_cor=True)), encoding="utf-8")
    (MARCA / "logo.svg").write_text(logo_svg(), encoding="utf-8")
    (MARCA / "logo-uma-cor.svg").write_text(logo_svg(uma_cor=True), encoding="utf-8")
    (TELA / "marca.svg").write_text(svg(512, 512, simbolo_svg()), encoding="utf-8")
    simbolo_png(512).save(MARCA / "simbolo.png")
    logo_png(240).save(MARCA / "logo.png")
    # Ícone do programa (site, computador): azulejo claro com o símbolo.
    icone = simbolo_png(512, .78, FUNDO, .22)
    icone.save(RAIZ / "notadireta" / "dados" / "icone.png")
    icone.save(RAIZ / "notadireta" / "dados" / "icone.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    # Android: ícones antigos por densidade e a frente do ícone adaptável (desenho na zona segura).
    for pasta, lado in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        simbolo_png(lado, .78, FUNDO, .22).save(RES / f"mipmap-{pasta}" / "ic_launcher.png")
    simbolo_png(432, .56).save(RES / "drawable" / "ic_frente.png")
    cores = RES / "values" / "cores_icone.xml"
    cores.write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="destaque_icone">{FUNDO}</color>\n</resources>\n', encoding="utf-8")
    print("Marca gerada em", MARCA)


if __name__ == "__main__":
    gerar()
