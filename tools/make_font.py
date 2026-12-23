"""웹페이지 글꼴 만들기: Pretendard 를 가로 95% 로 줄이고(장평) 자주 쓰는 글자만 남긴다.

    pip install fonttools brotli
    python tools/make_font.py PretendardVariable.ttf docs/fonts/fw-sans.woff2

원본: npm pretendard 의 dist/public/variable/PretendardVariable.ttf (SIL OFL 1.1).
라이선스상 고친 글꼴에는 원래 이름을 쓸 수 없어서 이름을 'FW Sans' 로 바꾼다.
"""
import sys

from fontTools import subset
from fontTools.ttLib import TTFont

WIDTH = 0.95


def ks_hangul():
    """KS X 1001 완성형 한글 2350자."""
    for hi in range(0xB0, 0xC9):
        for lo in range(0xA1, 0xFF):
            yield ord(bytes([hi, lo]).decode("euc-kr"))


def narrow(font):
    x = lambda v: round(v * WIDTH)
    glyf = font["glyf"]
    for name in font.getGlyphOrder():
        g = glyf[name]
        if g.isComposite():
            for c in g.components:
                c.x = x(c.x)
        elif g.numberOfContours > 0:
            g.coordinates.scale((WIDTH, 1))
            g.coordinates.toInt()
        for var in font["gvar"].variations.get(name, []):
            var.coordinates = [p and (x(p[0]), p[1]) for p in var.coordinates]
    for name in font.getGlyphOrder():
        glyf[name].recalcBounds(glyf)
        adv, _ = font["hmtx"][name]
        font["hmtx"][name] = (x(adv), getattr(glyf[name], "xMin", 0) or 0)


def main(src, out):
    font = TTFont(src)
    opt = subset.Options(layout_features=["tnum", "ccmp", "locl", "mark"], hinting=False, notdef_outline=True)
    opt.drop_tables += ["HVAR", "MVAR", "GPOS"]  # 폭이 달라져서 맞지 않는 표
    s = subset.Subsetter(opt)
    s.populate(unicodes=[*range(0x20, 0x7F), *range(0xA0, 0x100), *range(0x2010, 0x2027), *range(0x3131, 0x3164),
                         0x2039, 0x203A, 0x20A9, *range(0x2190, 0x2194), 0x21BB, *range(0x3008, 0x3012), *ks_hangul()])
    s.subset(font)
    narrow(font)
    for r in list(font["name"].names):
        if r.nameID in (1, 3, 4, 6, 16, 25):
            r.string = "FWSans" if r.nameID in (6, 25) else "FW Sans"
    font.flavor = "woff2"
    font.save(out)


if __name__ == "__main__":
    main(*sys.argv[1:])
