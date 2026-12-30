"""Render Link Guard's localized media without a browser, network or AI imagery.

Usage: python tools/design.py [--output assets] [--skip-stickers]
Requires Pillow, Inter (regular + bold; see font_paths), and ffmpeg with libvpx-vp9
for transparent video stickers. Set LINK_GUARD_FONT_DIR for a custom font location.
"""

import argparse
import math
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "assets"
PAPER = "#F5F4ED"
INK = "#182724"
MUTED = "#45534E"
RULE = "#CDD2C8"
WHITE = "#FFFEF5"
GREEN = "#1F6C52"
AMBER = "#8D570C"
RED = "#983C32"
GOLD = "#E8C882"

# All captions and callback behavior are independent of these media assets.
# Descriptions are conservative: "safe" is not a guarantee of absolute safety.
COPY = {
    "ru": {
        "menu": ("Проверяйте.\nНе рискуйте.", "Ссылки, файлы и QR-коды. Защита от мошенничества.", "Ссылки  /  Файлы  /  QR"),
        "link": ("Проверка\nссылок", "Узнайте о рисках до перехода на сайт.", "Домен  /  SSL  /  Редиректы"),
        "file": ("Проверка\nфайлов", "Проверьте подозрительный файл перед открытием.", "APK  /  EXE  /  Архивы"),
        "connect": ("Защита\nчатов", "Предупреждения об опасных сообщениях.", "Личные чаты  /  Группы"),
        "guide": ("Гид по\nзащите", "Распознавайте обман и защищайте аккаунт.", "Правила безопасности"),
        "history": ("История\nпроверок", "Все ваши проверки в одном месте.", "Результаты  /  Статистика"),
        "premium": ("Link Guard\nPremium", "Безлимитные проверки и подробные отчёты.", "Защита чатов 24/7"),
        "lang": ("Выберите\nязык", "Настройте язык интерфейса.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явных угроз\nне найдено", "Результат не гарантирует безопасность.", "Сохраняйте осторожность"),
        "warning": ("Есть признаки\nриска", "Проверьте отправителя и содержимое.", "Не спешите открывать"),
        "danger": ("Высокий\nриск", "Не открывайте и не вводите данные.", "Не доверяйте содержимому"),
    },
    "en": {
        "menu": ("Check first.\nStay safer.", "Links, files and QR codes. Protection from scams.", "Links  /  Files  /  QR"),
        "link": ("Link\ncheck", "Look for risks before visiting a website.", "Domain  /  SSL  /  Redirects"),
        "file": ("File\ncheck", "Check suspicious files before opening them.", "APK  /  EXE  /  Archives"),
        "connect": ("Chat\nprotection", "Warnings about potentially harmful messages.", "Private chats  /  Groups"),
        "guide": ("Safety\nguide", "Spot scams and protect your account.", "Safety tips"),
        "history": ("Check\nhistory", "All your checks in one place.", "Results  /  Statistics"),
        "premium": ("Link Guard\nPremium", "Unlimited checks and detailed reports.", "Chat protection 24/7"),
        "lang": ("Choose a\nlanguage", "Set the language of your interface.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("No obvious\nthreats found", "A clean result cannot guarantee safety.", "Stay alert"),
        "warning": ("Signs of\nrisk", "Verify the sender and the content.", "Pause before opening"),
        "danger": ("High\nrisk", "Do not open or enter any personal data.", "Do not trust the content"),
    },
    "uk": {
        "menu": ("Перевіряйте.\nНе ризикуйте.", "Посилання, файли та QR-коди. Захист від шахраїв.", "Посилання  /  Файли  /  QR"),
        "link": ("Перевірка\nпосилань", "Дізнайтеся про ризики до відвідування сайту.", "Домен  /  SSL  /  Редиректи"),
        "file": ("Перевірка\nфайлів", "Перевірте підозрілий файл перед відкриттям.", "APK  /  EXE  /  Архіви"),
        "connect": ("Захист\nчатів", "Попередження про небезпечні повідомлення.", "Особисті чати  /  Групи"),
        "guide": ("Гід із\nзахисту", "Розпізнавайте обман і захищайте акаунт.", "Правила безпеки"),
        "history": ("Історія\nперевірок", "Усі ваші перевірки в одному місці.", "Результати  /  Статистика"),
        "premium": ("Link Guard\nPremium", "Необмежені перевірки та детальні звіти.", "Захист чатів 24/7"),
        "lang": ("Оберіть\nмову", "Налаштуйте мову інтерфейсу.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явних загроз\nне виявлено", "Результат не гарантує безпеку.", "Залишайтеся уважними"),
        "warning": ("Є ознаки\nризику", "Перевірте відправника і вміст.", "Не поспішайте відкривати"),
        "danger": ("Високий\nризик", "Не відкривайте і не вводьте дані.", "Не довіряйте вмісту"),
    },
    "es": {
        "menu": ("Revisa antes.\nEvita riesgos.", "Enlaces, archivos y códigos QR. Protección frente a estafas.", "Enlaces  /  Archivos  /  QR"),
        "link": ("Revisión de\nenlaces", "Busca riesgos antes de visitar una web.", "Dominio  /  SSL  /  Redirecciones"),
        "file": ("Revisión de\narchivos", "Revisa los archivos sospechosos antes de abrirlos.", "APK  /  EXE  /  Archivos"),
        "connect": ("Protección\nde chats", "Avisos sobre mensajes potencialmente dañinos.", "Chats privados  /  Grupos"),
        "guide": ("Guía de\nseguridad", "Detecta estafas y protege tu cuenta.", "Consejos de seguridad"),
        "history": ("Historial de\nrevisiones", "Todas tus revisiones en un mismo lugar.", "Resultados  /  Estadísticas"),
        "premium": ("Link Guard\nPremium", "Revisiones sin límite e informes detallados.", "Protección de chats 24/7"),
        "lang": ("Elige un\nidioma", "Configura el idioma de la interfaz.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Sin amenazas\nevidentes", "Un resultado limpio no garantiza la seguridad.", "Mantén la atención"),
        "warning": ("Señales de\nriesgo", "Verifica el remitente y el contenido.", "No lo abras todavía"),
        "danger": ("Riesgo\nalto", "No lo abras ni introduzcas tus datos.", "No confíes en el contenido"),
    },
}

SECTION = {"ru": "ЦИФРОВАЯ БЕЗОПАСНОСТЬ", "en": "DIGITAL SAFETY", "uk": "ЦИФРОВА БЕЗПЕКА", "es": "SEGURIDAD DIGITAL"}
SCREENS = tuple(COPY["en"])
STICKERS = {"hello": "menu", "scan": "link", "safe": "safe", "warning": "warning", "danger": "danger", "guard": "connect"}

# Background, illustration color and title/metadata color.
THEMES = {
    "safe": ("#E7F1E7", GREEN, GREEN),
    "warning": ("#FFF0D6", AMBER, AMBER),
    "danger": ("#FBE6E0", RED, RED),
    "premium": (INK, "#B29661", GOLD),
}


def font_paths():
    custom = os.getenv("LINK_GUARD_FONT_DIR")
    candidates = ([Path(custom)] if custom else [
        Path("/usr/share/fonts/truetype/artifacts/inter"),
        Path("/usr/share/fonts/opentype/inter"),
        Path("/usr/share/fonts/truetype/inter"),
        Path("/usr/share/fonts/truetype/dejavu"),
    ])
    names = [("Inter_400Regular.ttf", "Inter_700Bold.ttf"),
             ("Inter-Regular.ttf", "Inter-Bold.ttf"),
             ("Inter-Regular.otf", "Inter-Bold.otf"),
             ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")]
    for folder in candidates:
        for regular, bold in names:
            if (folder / regular).is_file() and (folder / bold).is_file():
                return folder / regular, folder / bold
    raise RuntimeError("Install Inter regular/bold or set LINK_GUARD_FONT_DIR")


@lru_cache(maxsize=256)
def font(size, bold=False):
    return ImageFont.truetype(str(font_paths()[int(bold)]), size)


def fit(draw, lines, width, max_size, min_size=32):
    for size in range(max_size, min_size - 1, -1):
        f = font(size, True)
        if all(draw.textlength(line, font=f) <= width for line in lines):
            return f
    raise ValueError(f"Text cannot fit at {min_size}px: {lines}")


def wrap(draw, text, f, width):
    lines, line = [], ""
    for word in text.split():
        proposal = f"{line} {word}" if line else word
        if draw.textlength(proposal, font=f) > width and line:
            lines.append(line)
            line = word
        else:
            line = proposal
    if line:
        lines.append(line)
    if len(lines) > 2 or any(draw.textlength(line, font=f) > width for line in lines):
        raise ValueError(f"Too much copy: {text}")
    return lines


# Icons rendered at 2x from the same vector-style coordinate space. Rounded line
# caps and consistent stroke weight keep recognition at Telegram's thumbnail size.
class Glyph:
    def __init__(self, size=384):
        self.size = size
        self.s = size * 2 / 256
        self.img = Image.new("RGBA", (size * 2, size * 2))
        self.d = ImageDraw.Draw(self.img)

    def pt(self, point):
        return tuple(round(x * self.s) for x in point)

    def box(self, box):
        return tuple(round(x * self.s) for x in box)

    def line(self, points, c, w=8):
        p = [self.pt(p) for p in points]
        width = round(w * self.s)
        self.d.line(p, fill=c, width=width, joint="curve")
        r = width / 2
        for x, y in p:
            self.d.ellipse((round(x-r), round(y-r), round(x+r), round(y+r)), fill=c)

    def poly(self, points, c):
        self.d.polygon([self.pt(p) for p in points], fill=c)

    def circle(self, x, y, r, c, w=0):
        self.d.ellipse(self.box((x-r, y-r, x+r, y+r)), fill=c if not w else None,
                       outline=c if w else None, width=round(w * self.s) if w else 1)

    def rounded(self, box, radius, c, w=0):
        self.d.rounded_rectangle(self.box(box), radius=round(radius*self.s), fill=c if not w else None,
                                 outline=c if w else None, width=round(w*self.s) if w else 1)

    def arc(self, box, a, b, c, w=8):
        self.d.arc(self.box(box), a, b, fill=c, width=round(w*self.s))

    def star(self, x, y, radius, c):
        self.poly([(x+math.cos(-math.pi/2+i*math.pi/5)*radius*(1 if i%2==0 else .44),
                    y+math.sin(-math.pi/2+i*math.pi/5)*radius*(1 if i%2==0 else .44))
                   for i in range(10)], c)

    def finish(self):
        return self.img.resize((self.size, self.size), Image.Resampling.LANCZOS)


def shield(g, color, size=1, dx=0, dy=0):
    pts = [(128,28),(207,58),(207,130),(194,173),(164,205),(128,230),
           (92,205),(62,173),(49,130),(49,58),(128,28)]
    pts = [((x-128)*size+128+dx,(y-128)*size+128+dy) for x,y in pts]
    g.line(pts, color, 12 * size)


def check(g, color, dx=0, dy=0, s=1):
    g.line([(x*s+dx, y*s+dy) for x,y in [(86,132),(114,160),(175,97)]], color, 13*s)


def chain(g, color, thickness=12, center=(128,128), length=1):
    # Two interlocking rounded rectangles, with open inner arcs at the junction.
    layer = Image.new("RGBA", g.img.size)
    d = ImageDraw.Draw(layer)
    w = round(thickness*g.s*length)
    for x1,x2 in ((-71,6),(-6,71)):
        box = (128+x1*length,128-30*length,128+x2*length,128+30*length)
        d.rounded_rectangle(g.box(box),radius=round(30*g.s*length),outline=color,width=w)
    layer = layer.rotate(45, resample=Image.Resampling.BICUBIC)
    g.img.alpha_composite(layer, dest=g.pt((center[0]-128,center[1]-128)))


def glyph(name, color=WHITE, size=384):
    g = Glyph(size)
    if name == "menu":
        shield(g,color)
        chain(g,color,thickness=13,length=.74)
    elif name == "link":
        chain(g,color,thickness=13,length=1.08)
        for x,y,sx,sy in [(28,28,1,1),(228,28,-1,1),(28,228,1,-1),(228,228,-1,-1)]:
            g.line([(x,y+34*sy),(x,y),(x+34*sx,y)],color,6)
    elif name == "file":
        g.line([(64,216),(48,216),(48,36),(153,36),(208,91),(208,120)],color,10)
        g.line([(153,36),(153,91),(208,91)],color,10)
        for y, x1 in [(116,142),(148,128),(180,104)]:
            g.line([(76,y),(x1,y)],color,9)
        g.circle(173,171,45,color,10)
        g.line([(205,204),(229,229)],color,13)
    elif name == "connect":
        g.line([(111,150),(52,150),(28,171),(28,49),(177,49),(177,88)],color,10)
        g.line([(90,102),(237,102),(237,210),(210,210),(188,230),(188,210),(90,210),(90,102)],color,10)
        for x in (132,163,194):
            g.circle(x,156,6,color)
    elif name == "guide":
        g.line([(128,66),(91,48),(36,48),(36,192),(91,192),(128,211),(165,192),(220,192),
                (220,48),(165,48),(128,66),(128,211)],color,10)
        for y in (90,119,148):
            g.line([(59,y),(89,y),(103,y+7)],color,7)
        g.line([(151,125),(169,144),(199,108)],color,10)
    elif name == "history":
        g.arc((37,35,221,219), 215, 535, color, 12)
        g.line([(31,43),(28,104),(88,93)],color,12)
        g.line([(128,72),(128,130),(166,150)],color,12)
        for x,y in [(128,46),(210,128),(128,208)]:
            g.circle(x,y,5,color)
    elif name == "premium":
        shield(g,color,size=.96)
        g.star(128,127,45,color)
        g.line([(28,71),(15,71)],color,7)
        g.line([(228,71),(241,71)],color,7)
    elif name == "lang":
        g.circle(128,128,96,color,10)
        g.d.ellipse(g.box((84,32,172,224)),outline=color,width=round(9*g.s))
        g.line([(34,128),(222,128)],color,9)
        g.arc((48,59,208,112),0,180,color,7)
        g.arc((48,146,208,199),180,360,color,7)
    elif name == "safe":
        shield(g,color)
        check(g,color)
    elif name == "warning":
        g.line([(128,31),(229,213),(27,213),(128,31)],color,13)
        g.line([(128,96),(128,151)],color,14)
        g.circle(128,182,8,color)
    elif name == "danger":
        g.line([(87,28),(169,28),(228,87),(228,169),(169,228),(87,228),(28,169),(28,87),(87,28)],color,13)
        g.line([(91,91),(165,165)],color,14)
        g.line([(165,91),(91,165)],color,14)
    else:
        raise ValueError(name)
    return g.finish()


def stamp(im, box, name, color):
    d = ImageDraw.Draw(im)
    x,y,x1,y1 = box
    # A chamfered instrument plate, intentionally flat rather than a glow card.
    d.polygon([(x,y),(x1-36,y),(x1,y+36),(x1,y1),(x+36,y1),(x,y1-36)],fill=color)
    # Four small inlaid alignment marks, also clear against bright chat themes.
    for px,py,dx,dy in [(x+22,y+22,1,1),(x1-22,y+58,-1,1),
                         (x+22,y1-58,1,-1),(x1-22,y1-22,-1,-1)]:
        d.line([(px,py+dy*13),(px,py),(px+dx*13,py)],fill=WHITE,width=2)
    sz = 322
    icon = glyph(name,WHITE if name != "premium" else INK,sz)
    im.paste(icon,(x+(x1-x-sz)//2,y+(y1-y-sz)//2),icon)


def banner(lang, name):
    bg, accent, title_color = THEMES.get(name, (PAPER, INK, INK))
    d_color = "#D3D7C8" if name == "premium" else MUTED
    rule = "#4E625A" if name == "premium" else RULE
    brand_color = WHITE if name == "premium" else INK
    im = Image.new("RGB",(1280,720),bg)
    d = ImageDraw.Draw(im)
    title, sub, footer = COPY[lang][name]
    left, right = 64, 1216
    # Signature is a shield containing two linked loops. Keep logo consistent in avatar.
    d.rounded_rectangle((64,45,116,97),radius=10,fill=brand_color)
    icon = glyph("menu", INK if name == "premium" else WHITE,40)
    im.paste(icon,(70,51),icon)
    d.text((133,71),"Link Guard",font=font(38,True),fill=brand_color,anchor="lm")
    tag = SECTION[lang]
    d.text((right,72),tag,font=font(25,True),fill=d_color,anchor="rm")
    d.line([(left,122),(right,122)],fill=rule,width=2)
    # Title and summary get the largest uninterrupted field on the card.
    ts = title.splitlines()
    tf = fit(d,ts,748,82,min_size=66)
    for i,line in enumerate(ts):
        d.text((left,174+i*100),line,font=tf,fill=title_color,anchor="lt")
    sub_font = font(39)
    sub_lines = wrap(d,sub,sub_font,735)
    for i,line in enumerate(sub_lines):
        d.text((left,416+i*51),line,font=sub_font,fill=d_color,anchor="lt")
    stamp(im,(850,153,right,579),name,accent)
    d.line([(left,618),(right,618)],fill=rule,width=2)
    # The footer is a single useful context line rather than a row of tiny pills.
    f = fit(d,[footer],1040,32,min_size=28)
    d.text((left,662),footer,font=f,fill=title_color,anchor="lm")
    d.line([(1169,662),(1216,662)],fill=title_color,width=3)
    return im


def avatar():
    im = Image.new("RGB",(1024,1024),INK)
    # Avatar must survive a circular crop and remain clear at 40px.
    icon = glyph("menu",WHITE,810)
    im.paste(icon,(107,107),icon)
    return im


def sticker_frame(name, i, frames):
    target = STICKERS[name]
    accent = THEMES.get(target,(PAPER,INK,INK))[1]
    phase = 2*math.pi*i/frames
    scale = 1+.035*math.sin(phase)
    offset = round(8*math.sin(phase))
    im = Image.new("RGBA",(512,512))
    d = ImageDraw.Draw(im)
    # A white keyline against dark chats and a solid ink field against light chats.
    sz = round(400*scale)
    x,y = (512-sz)//2,(512-sz)//2+offset
    d.rounded_rectangle((x-10,y-10,x+sz+10,y+sz+10),radius=90,fill=WHITE,outline=INK,width=4)
    d.rounded_rectangle((x,y,x+sz,y+sz),radius=80,fill=accent)
    icon = glyph(target,WHITE,round(335*scale))
    im.alpha_composite(icon,dest=((512-icon.width)//2,(512-icon.height)//2+offset))
    return im


def sticker_webm(name, out, fps=30, frames=48):
    path = out / "stickers" / f"{name}.webm"
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Install ffmpeg or use --skip-stickers to preserve existing files")
    # Telegram video stickers: WebM VP9, transparent, <= 3 s, <=30 FPS, 512 px, no audio, <= 256 KB.
    for crf in (37,44,50):
        cmd = [ffmpeg,"-y","-loglevel","error","-f","rawvideo","-pixel_format","rgba",
               "-video_size","512x512","-framerate",str(fps),"-i","pipe:0","-c:v","libvpx-vp9",
               "-pix_fmt","yuva420p","-deadline","good","-cpu-used","2","-b:v","0",
               "-crf",str(crf),"-auto-alt-ref","0","-an",str(path)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            for i in range(frames):
                proc.stdin.write(sticker_frame(name,i,frames).tobytes())
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError(f"Failed to encode {path}")
        if path.stat().st_size <= 256*1024:
            return
    raise RuntimeError(f"Sticker {path} still exceeds the Telegram size limit")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=OUT)
    p.add_argument("--skip-stickers",action="store_true",help="Only generate localized photos and avatar")
    args = p.parse_args()
    out = args.output
    print("Fonts:", *font_paths())
    assert all(tuple(items) == SCREENS for items in COPY.values())
    for lang in COPY:
        (out/lang).mkdir(parents=True,exist_ok=True)
        for name in SCREENS:
            banner(lang,name).save(out/lang/f"{name}.jpg",quality=90,subsampling=0,optimize=True)
    avatar().save(out/"avatar.jpg",quality=94,subsampling=0,optimize=True)
    if not args.skip_stickers:
        (out/"stickers").mkdir(parents=True,exist_ok=True)
        for name in STICKERS:
            sticker_webm(name,out)
    print(f"Rendered {len(COPY)*len(SCREENS)} banners and avatar to {out}")


if __name__ == "__main__":
    main()
