"""Перерисовывает картинки в assets/:  python tools/make_banners.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, S = 1280, 640, 2  # S — суперсэмплинг для гладких краёв
OUT = Path(__file__).resolve().parent.parent / "assets"
FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
WHITE = (255, 255, 255)

# имя: (акцентный цвет, значок, подпись)
BANNERS = {
    "menu": ((56, 139, 253), "check", "LINK GUARD"),
    "link": ((56, 189, 248), "link", "LINK SCAN"),
    "file": ((167, 139, 250), "file", "FILE SCAN"),
    "help": ((45, 212, 191), "question", "HOW IT WORKS"),
    "lang": ((129, 140, 248), "globe", "LANGUAGE"),
    "connect": ((244, 114, 182), "link", "PROTECT CHATS"),
    "safe": ((52, 211, 153), "check", "SAFE"),
    "warning": ((251, 191, 36), "bang", "CAUTION"),
    "danger": ((248, 81, 73), "cross", "DANGER"),
}


def p(*xy):
    return [v * S for v in xy]


def icon(d, kind, cx, cy, color):
    def line(pts, width=22):
        pts = [(x * S, y * S) for x, y in pts]
        d.line(pts, fill=color, width=width * S, joint="curve")
        r = width * S / 2
        for x, y in (pts[0], pts[-1]):
            d.ellipse([x - r, y - r, x + r, y + r], fill=color)

    def dot(x, y, r=14):
        d.ellipse(p(x - r, y - r, x + r, y + r), fill=color)

    if kind == "check":
        line([(cx - 55, cy), (cx - 15, cy + 40), (cx + 60, cy - 42)])
    elif kind == "cross":
        line([(cx - 45, cy - 45), (cx + 45, cy + 45)])
        line([(cx + 45, cy - 45), (cx - 45, cy + 45)])
    elif kind == "bang":
        line([(cx, cy - 60), (cx, cy + 15)], 26)
        dot(cx, cy + 60, 16)
    elif kind == "question":
        d.arc(p(cx - 45, cy - 70, cx + 45, cy + 15), 180, 90, fill=color, width=22 * S)
        dot(cx - 34, cy - 27, 11)
        line([(cx, cy + 6), (cx, cy + 25)])
        dot(cx, cy + 65, 15)
    elif kind == "link":
        for x in (cx - 92, cx + 12):
            d.rounded_rectangle(p(x, cy - 34, x + 80, cy + 34), radius=34 * S,
                                outline=color, width=16 * S)
        line([(cx - 40, cy), (cx + 40, cy)], 16)
    elif kind == "file":
        line([(cx + 15, cy - 65), (cx - 45, cy - 65), (cx - 45, cy + 65),
              (cx + 45, cy + 65), (cx + 45, cy - 35), (cx + 15, cy - 65),
              (cx + 15, cy - 35), (cx + 45, cy - 35)], 14)
        for y in (cy + 2, cy + 32):
            line([(cx - 20, y), (cx + 20, y)], 12)
    elif kind == "globe":
        for box in ((-68, -68, 68, 68), (-30, -68, 30, 68)):
            d.ellipse(p(cx + box[0], cy + box[1], cx + box[2], cy + box[3]),
                      outline=color, width=11 * S)
        line([(cx - 64, cy), (cx + 64, cy)], 11)


def banner(accent, kind, title):
    base = Image.new("RGB", (W * S, H * S))
    d = ImageDraw.Draw(base)
    for y in range(H * S):  # тёмный градиент
        t = y / (H * S)
        d.line([(0, y), (W * S, y)], fill=(int(13 + 9 * t), int(17 + 13 * t), int(30 + 22 * t)))
    glow = Image.new("L", base.size, 0)
    ImageDraw.Draw(glow).ellipse(p(390, 0, 890, 500), fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(90 * S))
    base.paste(Image.new("RGB", base.size, accent), (0, 0), glow)
    d = ImageDraw.Draw(base)
    for x in range(40, W, 48):  # точечная сетка
        for y in range(40, H, 48):
            d.ellipse(p(x - 1.5, y - 1.5, x + 1.5, y + 1.5), fill=(70, 82, 110))
    shield = [(640, 80), (788, 135), (778, 290), (728, 375), (640, 432),
              (552, 375), (502, 290), (492, 135)]
    d.polygon([(x * S, y * S) for x, y in shield], fill=(17, 24, 42))
    d.line([(x * S, y * S) for x, y in shield + shield[:2]], fill=accent,
           width=10 * S, joint="curve")
    icon(d, kind, 640, 245, WHITE)
    d.text((640 * S, 525 * S), title, font=ImageFont.truetype(FONT, 82 * S),
           fill=WHITE, anchor="mm")
    d.rounded_rectangle(p(590, 588, 690, 596), radius=4 * S, fill=accent)
    return base.resize((W, H), Image.LANCZOS)


def avatar(accent=(56, 139, 253)):
    """Квадрат под круглую обрезку Telegram: щит крупно, без текста."""
    size = 640 * S
    base = Image.new("RGB", (size, size), (13, 17, 30))
    glow = Image.new("L", base.size, 0)
    ImageDraw.Draw(glow).ellipse(p(80, 80, 560, 560), fill=170)
    glow = glow.filter(ImageFilter.GaussianBlur(80 * S))
    base.paste(Image.new("RGB", base.size, accent), (0, 0), glow)
    d = ImageDraw.Draw(base)
    shield = [(320, 90), (510, 162), (496, 358), (433, 468), (320, 548),
              (207, 468), (144, 358), (130, 162)]
    d.polygon([(x * S, y * S) for x, y in shield], fill=(17, 24, 42))
    d.line([(x * S, y * S) for x, y in shield + shield[:2]], fill=WHITE,
           width=18 * S, joint="curve")
    d.line([(x * S, y * S) for x, y in ((235, 305), (296, 366), (412, 240))],
           fill=(52, 211, 153), width=44 * S, joint="curve")
    for x, y in ((235, 305), (412, 240)):
        d.ellipse(p(x - 22, y - 22, x + 22, y + 22), fill=(52, 211, 153))
    return base.resize((640, 640), Image.LANCZOS)


OUT.mkdir(exist_ok=True)
avatar().save(OUT / "avatar.jpg", quality=95)
for name, spec in BANNERS.items():
    banner(*spec).save(OUT / f"{name}.jpg", quality=90)
