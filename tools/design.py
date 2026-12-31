"""Render AntiScam's localized media without a browser, network or AI imagery.

Usage: python tools/design.py [--output assets] [--skip-stickers]
       python tools/design.py --screens menu file history [--output assets]
Requires Pillow, Inter (regular + bold; see font_paths), and ffmpeg with libvpx-vp9
for transparent video stickers. Set ANTISCAM_FONT_DIR for a custom font location.
"""

import argparse
import math
import os
import shutil
import subprocess
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "assets"
PAPER = "#F4F4ED"
INK = "#172620"
MUTED = "#46544D"
RULE = "#C6CDC4"
WHITE = "#F9FAF3"
MINT = "#BDEB9E"
GREEN = "#1E674D"
AMBER = "#86500B"
RED = "#9A3831"
GOLD = "#E9CB92"
BRAND = "AntiScam"

# All captions and callback behavior are independent of these media assets.
# Descriptions are conservative: "safe" is not a guarantee of absolute safety.
COPY = {
    "ru": {
        "menu": ("Проверяйте.\nНе рискуйте.", "Ссылки, файлы, QR-коды и подозрительные сообщения.", "Ссылки  /  Файлы  /  QR  /  Текст"),
        "link": ("Проверка\nссылок", "Проверьте адрес, не открывая ссылку.", "Адрес  /  Признаки риска"),
        "file": ("Проверка\nфайлов", "Проверьте подозрительный файл перед открытием.", "APK  /  EXE  /  Архивы"),
        "connect": ("Защита\nчатов", "Предупреждения об опасных сообщениях.", "Личные чаты  /  Группы"),
        "guide": ("Гид по\nзащите", "Распознавайте обман и защищайте аккаунт.", "Правила безопасности"),
        "history": ("История\nпроверок", "Недавние результаты и личные отчёты.", "Отчёты  /  TXT  /  JSON"),
        "premium": ("AntiScam\nPremium", "Безлимитные проверки и подробные отчёты.", "Защита чатов 24/7"),
        "lang": ("Выберите\nязык", "Настройте язык интерфейса.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явных угроз\nне найдено", "Результат не гарантирует безопасность.", "Сохраняйте осторожность"),
        "warning": ("Есть признаки\nриска", "Проверьте отправителя и содержимое.", "Не спешите открывать"),
        "danger": ("Высокий\nриск", "Не открывайте и не вводите данные.", "Не доверяйте содержимому"),
        "safety": ("Центр\nбезопасности", "Что делать, если вы столкнулись с мошенничеством.", "Инструкции  /  Действия"),
        "settings": ("Настройки\nбота", "Выберите язык и управляйте настройками.", "Язык  /  Приватность"),
        "scam": ("Проверка\nсообщений", "Пришлите подозрительный текст без личных данных.", "Признаки мошенничества"),
        "privacy": ("Данные и\nприватность", "Информация о данных и управление ими.", "Ваши данные  /  История"),
        "about": ("О проекте\nAntiScam", "Информация о проекте и его авторах.", "Команда  /  Контакты"),
        "campaign_referral": ("Пригласите\nдрузей", "Помогите близким вовремя заметить обман.", "Поделитесь AntiScam"),
        "campaign_news": ("Новости\nAntiScam", "Обновления, полезные функции и советы по безопасности.", "Что нового"),
        "campaign_daily": ("Совет\nдня", "Проверяйте отправителя и детали, прежде чем действовать.", "Безопасность каждый день"),
    },
    "en": {
        "menu": ("Check first.\nStay safer.", "Check links, files, QR codes and suspicious messages.", "Links  /  Files  /  QR  /  Text"),
        "link": ("Link\ncheck", "Review an address without opening the link.", "Address  /  Risk indicators"),
        "file": ("File\ncheck", "Check suspicious files before opening them.", "APK  /  EXE  /  Archives"),
        "connect": ("Chat\nprotection", "Warnings about potentially harmful messages.", "Private chats  /  Groups"),
        "guide": ("Safety\nguide", "Spot scams and protect your account.", "Safety tips"),
        "history": ("Check\nhistory", "Recent results and personal reports.", "Reports  /  TXT  /  JSON"),
        "premium": ("AntiScam\nPremium", "Unlimited checks and detailed reports.", "Chat protection 24/7"),
        "lang": ("Choose a\nlanguage", "Set the language of your interface.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("No obvious\nthreats found", "A clean result cannot guarantee safety.", "Stay alert"),
        "warning": ("Signs of\nrisk", "Verify the sender and the content.", "Pause before opening"),
        "danger": ("High\nrisk", "Do not open or enter any personal data.", "Do not trust the content"),
        "safety": ("Safety\ncenter", "What to do if you encounter a scam.", "Instructions  /  Next steps"),
        "settings": ("Bot\nsettings", "Set the language and manage your preferences.", "Language  /  Privacy"),
        "scam": ("Message\ncheck", "Send suspicious text without personal details.", "Scam indicators"),
        "privacy": ("Data and\nprivacy", "Learn about your data and manage it.", "Your data  /  History"),
        "about": ("About\nAntiScam", "Learn about the project and its creators.", "Team  /  Contacts"),
        "campaign_referral": ("Invite your\nfriends", "Help loved ones spot scams before they act.", "Share AntiScam"),
        "campaign_news": ("AntiScam\nnews", "Updates, useful tools and safety advice.", "What's new"),
        "campaign_daily": ("Tip of\nthe day", "Verify the sender and details before taking action.", "Everyday digital safety"),
    },
    "uk": {
        "menu": ("Перевіряйте.\nНе ризикуйте.", "Посилання, файли, QR-коди й підозрілі повідомлення.", "Посилання  /  Файли  /  QR  /  Текст"),
        "link": ("Перевірка\nпосилань", "Перевірте адресу, не відкриваючи посилання.", "Адреса  /  Ознаки ризику"),
        "file": ("Перевірка\nфайлів", "Перевірте підозрілий файл перед відкриттям.", "APK  /  EXE  /  Архіви"),
        "connect": ("Захист\nчатів", "Попередження про небезпечні повідомлення.", "Особисті чати  /  Групи"),
        "guide": ("Гід із\nзахисту", "Розпізнавайте обман і захищайте акаунт.", "Правила безпеки"),
        "history": ("Історія\nперевірок", "Недавні результати й особисті звіти.", "Звіти  /  TXT  /  JSON"),
        "premium": ("AntiScam\nPremium", "Необмежені перевірки та детальні звіти.", "Захист чатів 24/7"),
        "lang": ("Оберіть\nмову", "Налаштуйте мову інтерфейсу.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явних загроз\nне виявлено", "Результат не гарантує безпеку.", "Залишайтеся уважними"),
        "warning": ("Є ознаки\nризику", "Перевірте відправника і вміст.", "Не поспішайте відкривати"),
        "danger": ("Високий\nризик", "Не відкривайте і не вводьте дані.", "Не довіряйте вмісту"),
        "safety": ("Центр\nбезпеки", "Що робити, якщо ви зіткнулися із шахрайством.", "Інструкції  /  Дії"),
        "settings": ("Налаштування\nбота", "Оберіть мову та керуйте налаштуваннями.", "Мова  /  Приватність"),
        "scam": ("Перевірка\nповідомлень", "Надішліть підозрілий текст без особистих даних.", "Ознаки шахрайства"),
        "privacy": ("Дані та\nприватність", "Інформація про дані та керування ними.", "Ваші дані  /  Історія"),
        "about": ("Про проєкт\nAntiScam", "Інформація про проєкт і його авторів.", "Команда  /  Контакти"),
        "campaign_referral": ("Запросіть\nдрузів", "Допоможіть близьким вчасно помітити обман.", "Поділіться AntiScam"),
        "campaign_news": ("Новини\nAntiScam", "Оновлення, корисні функції та поради з безпеки.", "Що нового"),
        "campaign_daily": ("Порада\nдня", "Перевіряйте відправника й деталі, перш ніж діяти.", "Безпека щодня"),
    },
    "es": {
        "menu": ("Revisa antes.\nEvita riesgos.", "Revisa enlaces, archivos, QR y mensajes sospechosos.", "Enlaces  /  Archivos  /  QR  /  Texto"),
        "link": ("Revisión de\nenlaces", "Revisa una dirección sin abrir el enlace.", "Dirección  /  Señales de riesgo"),
        "file": ("Revisión de\narchivos", "Revisa los archivos sospechosos antes de abrirlos.", "APK  /  EXE  /  Archivos"),
        "connect": ("Protección\nde chats", "Avisos sobre mensajes potencialmente dañinos.", "Chats privados  /  Grupos"),
        "guide": ("Guía de\nseguridad", "Detecta estafas y protege tu cuenta.", "Consejos de seguridad"),
        "history": ("Historial de\nrevisiones", "Resultados recientes e informes personales.", "Informes  /  TXT  /  JSON"),
        "premium": ("AntiScam\nPremium", "Revisiones sin límite e informes detallados.", "Protección de chats 24/7"),
        "lang": ("Elige un\nidioma", "Configura el idioma de la interfaz.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Sin amenazas\nevidentes", "Un resultado limpio no garantiza la seguridad.", "Mantén la atención"),
        "warning": ("Señales de\nriesgo", "Verifica el remitente y el contenido.", "No lo abras todavía"),
        "danger": ("Riesgo\nalto", "No lo abras ni introduzcas tus datos.", "No confíes en el contenido"),
        "safety": ("Centro de\nseguridad", "Qué hacer si te encuentras con una estafa.", "Instrucciones  /  Pasos"),
        "settings": ("Ajustes\ndel bot", "Elige el idioma y gestiona las preferencias.", "Idioma  /  Privacidad"),
        "scam": ("Revisión de\nmensajes", "Envía el texto sospechoso sin datos personales.", "Indicios de estafa"),
        "privacy": ("Datos y\nprivacidad", "Consulta y gestiona la información de tus datos.", "Tus datos  /  Historial"),
        "about": ("Acerca de\nAntiScam", "Conoce el proyecto y a sus creadores.", "Equipo  /  Contactos"),
        "campaign_referral": ("Invita a tus\namigos", "Ayuda a tus seres queridos a detectar estafas.", "Comparte AntiScam"),
        "campaign_news": ("Noticias de\nAntiScam", "Novedades, funciones útiles y consejos de seguridad.", "Qué hay de nuevo"),
        "campaign_daily": ("Consejo\ndel día", "Verifica el remitente y los detalles antes de actuar.", "Seguridad digital cada día"),
    },
}

SECTION = {"ru": "ЦИФРОВАЯ БЕЗОПАСНОСТЬ", "en": "DIGITAL SAFETY", "uk": "ЦИФРОВА БЕЗПЕКА", "es": "SEGURIDAD DIGITAL"}
SCREENS = tuple(COPY["en"])
STICKERS = {"hello": "menu", "scan": "link", "safe": "safe", "warning": "warning", "danger": "danger", "guard": "connect"}

# Background, illustration color and title/metadata color.
THEMES = {
    "menu": (INK, MINT, WHITE),
    "safe": ("#E5F0E5", GREEN, GREEN),
    "warning": ("#FFF0D5", AMBER, AMBER),
    "danger": ("#FCE7E1", RED, RED),
    "premium": (INK, GOLD, GOLD),
    "safety": ("#E7EDF0", "#294D62", INK),
    "campaign_referral": (INK, MINT, WHITE),
    "campaign_news": (PAPER, "#285448", INK),
    "campaign_daily": ("#E7EDF0", "#294D62", INK),
}


def font_paths():
    custom = os.getenv("ANTISCAM_FONT_DIR") or os.getenv("LINK_GUARD_FONT_DIR")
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
    raise RuntimeError("Install Inter regular/bold or set ANTISCAM_FONT_DIR")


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
        # Original AntiScam mark: a shield with a bold A cut into its center.
        g.poly([(128,18),(218,54),(218,137),(190,181),(128,232),
                (66,181),(38,137),(38,54)],color)
        clear = (0,0,0,0)
        g.poly([(75,169),(118,71),(140,71),(101,169)],clear)
        g.poly([(118,71),(140,71),(184,169),(158,169)],clear)
        g.poly([(100,134),(155,134),(163,153),(92,153)],clear)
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
    elif name == "safety":
        # A first-response checklist, deliberately distinct from the safe verdict.
        g.line([(91,50),(49,50),(49,230),(207,230),(207,50),(165,50)],color,10)
        g.rounded((91,28,165,68),9,color,10)
        for y in (105,148,191):
            g.line([(75,y),(86,y+10),(104,y-10)],color,9)
            g.line([(127,y),(180,y)],color,8)
    elif name == "settings":
        for y,x in [(63,99),(128,165),(193,116)]:
            g.line([(34,y),(x-22,y)],color,10)
            g.line([(x+22,y),(222,y)],color,10)
            g.circle(x,y,21,color,10)
    elif name == "scam":
        g.line([(39,45),(219,45),(219,164),(181,164),(181,216),
                (130,164),(39,164),(39,45)],color,10)
        g.line([(128,74),(128,114)],color,13)
        g.circle(128,138,7,color)
        g.line([(65,84),(87,84)],color,7)
        g.line([(65,106),(83,106)],color,7)
    elif name == "privacy":
        g.arc((81,34,175,143),180,360,color,12)
        g.line([(81,89),(81,112)],color,12)
        g.line([(175,89),(175,112)],color,12)
        g.rounded((55,108,201,218),19,color,12)
        g.circle(128,148,13,color)
        g.line([(128,149),(128,180)],color,11)
    elif name == "about":
        g.circle(128,128,95,color,11)
        g.circle(128,82,9,color)
        g.line([(128,116),(128,174)],color,13)
        g.line([(110,174),(148,174)],color,9)
    elif name == "campaign_referral":
        g.circle(90,80,30,color,10)
        g.arc((37,132,143,215),180,360,color,10)
        g.line([(37,174),(37,205),(143,205),(143,174)],color,10)
        g.circle(183,105,24,color,9)
        g.arc((153,149,229,205),180,355,color,9)
        g.line([(170,43),(220,43)],color,9)
        g.line([(195,18),(195,68)],color,9)
    elif name == "campaign_news":
        g.line([(55,34),(207,34),(207,191),(182,219),(45,219),(25,200),(25,91),(55,91)],color,10)
        g.line([(55,34),(55,190),(45,219)],color,10)
        g.rounded((81,60,182,106),5,color,8)
        for y in (135,160,185):
            g.line([(85,y),(178,y)],color,8)
    elif name == "campaign_daily":
        g.rounded((32,54,224,225),18,color,11)
        g.line([(32,108),(224,108)],color,10)
        for x in (80,176):
            g.line([(x,30),(x,75)],color,11)
        g.line([(79,165),(113,197),(178,136)],color,13)
    else:
        raise ValueError(name)
    return g.finish()


def blend(a,b,amount):
    """Mix colors for the restrained technical plate; no random gradients."""
    return tuple(round(int(a[i:i+2],16)*(1-amount)+int(b[i:i+2],16)*amount) for i in (1,3,5))


def stamp(im, box, name, color):
    d = ImageDraw.Draw(im)
    x,y,x1,y1 = box
    dark_glyph = name in {"menu", "premium", "campaign_referral"}
    foreground = INK if dark_glyph else WHITE
    line = blend(color, foreground, .24)
    shadow = blend(color, INK, .28)
    # Flat, offset double plate and precise clipped corners form a distinctive
    # inspection window. Decoration is subtle, leaving the glyph high contrast.
    points = [(x,y+28),(x+28,y),(x1,y),(x1,y1-28),(x1-28,y1),(x,y1)]
    d.polygon([(px+7,py+7) for px,py in points],fill=shadow)
    d.polygon(points,fill=color)
    d.line(points+[points[0]],fill=line,width=2)
    inner = (x+24,y+24,x1-24,y1-24)
    d.line([(inner[0],inner[1]+24),(inner[0],inner[3]),(inner[2]-22,inner[3])],fill=line,width=2)
    d.line([(inner[0]+22,inner[1]),(inner[2],inner[1]),(inner[2],inner[3]-24)],fill=line,width=2)
    cx,cy = (x+x1)//2, (y+y1)//2
    for r in (148,170):
        d.ellipse((cx-r,cy-r,cx+r,cy+r),outline=line,width=2)
    # Four small notches distinguish the emblem from a generic app icon.
    for px,py,dx,dy in [(x+22,y+54,1,1),(x1-22,y+22,-1,1),
                         (x+22,y1-22,1,-1),(x1-22,y1-54,-1,-1)]:
        d.line([(px,py+dy*13),(px,py),(px+dx*13,py)],fill=foreground,width=3)
    icon = glyph(name,foreground,300 if name=="menu" else 280)
    im.paste(icon,(cx-icon.width//2,cy-icon.height//2),icon)


# The primary covers use the Mini App's lab and paper visual language. These
# are cover illustrations, not simulated scan results or status indicators.
LAB_SCREENS = ("menu", "file", "history", "premium", "safety", "safe", "warning", "danger", "link", "scam",
               "settings", "privacy", "guide", "about", "connect", "lang",
               "campaign_daily", "campaign_news", "campaign_referral")
LAB_DARK = "#101A16"
LAB_ACCENT = "#B9EB8F"
VERDICT_COLORS = {
    "safe": ("#E5F0E5", "#CEE4D4", GREEN, "#B2CCB9"),
    "warning": ("#FFF0D5", "#F5DEB0", AMBER, "#D7BF91"),
    "danger": ("#FCE7E1", "#F2CBC4", RED, "#E4B7AF"),
}


def lab_menu_art(im):
    d = ImageDraw.Draw(im)
    d.polygon([(910,0),(1280,0),(1280,720),(780,720)],fill="#1D2C24")
    d.polygon([(1170,0),(1280,0),(1280,720),(1040,720)],fill="#253B2D")
    for y in (144,576):
        x = round(910 - 130*y/720)
        d.line([(x,y),(1280,y)],fill="#41584A",width=2)
    for x in (974,1144):
        d.line([(x,132),(x,156)],fill="#78907A",width=3)
        d.line([(x,564),(x,588)],fill="#78907A",width=3)
    # Familiar mark in open space rather than a second icon inside a tile.
    icon = glyph("menu",LAB_ACCENT,426)
    im.paste(icon,(831,148),icon)


def lab_file_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill=LAB_DARK)
    # Folded paper specimen, with a large inspection lens in the foreground.
    paper = [(923,175),(1118,175),(1193,250),(1193,535),(923,535)]
    d.polygon([(x+13,y+13) for x,y in paper],fill="#263E2F")
    d.polygon(paper,fill=LAB_ACCENT)
    d.polygon([(1118,175),(1118,250),(1193,250)],fill="#92C777")
    for y,x2 in ((278,1076),(316,1105),(354,1054)):
        d.rounded_rectangle((958,y, x2,y+12),radius=6,fill="#283D2E")
    # The lens deliberately has no check mark or scan outcome inside it.
    d.line([(1169,496),(1239,566)],fill="#E9F4E6",width=24)
    d.ellipse((1048,375,1191,518),fill="#294437",outline="#EFF7EA",width=10)
    d.arc((1065,392,1174,501),206,286,fill="#A0C6AA",width=5)


def lab_history_art(im):
    d = ImageDraw.Draw(im)
    # Offset stack of paper receipts; the rows represent records, not scores.
    d.polygon([(906,156),(1187,156),(1187,535),(906,535)],fill="#81A289")
    points = [(884,177),(1165,177),(1165,557)]
    for x in range(1165,884,-14):
        points.extend([(x-7,565),(max(x-14,884),557)])
    points.extend([(884,557),(884,177)])
    d.polygon([(x+7,y+8) for x,y in points],fill="#B7CBB7")
    d.polygon(points,fill="#FAFCF4")
    d.rounded_rectangle((920,213,1018,232),radius=7,fill=INK)
    d.line([(920,258),(1129,258)],fill="#CBD7CA",width=3)
    for y,end in ((286,1110),(354,1080),(422,1129)):
        d.ellipse((920,y,948,y+28),outline=GREEN,width=5)
        d.rounded_rectangle((965,y+2,end,y+13),radius=5,fill=INK)
        d.rounded_rectangle((965,y+23,1031,y+30),radius=3,fill="#A2B0A3")
    for x in range(920,1120,21):
        d.line([(x,486),(x+11,486)],fill="#C2CFC0",width=3)
    d.rounded_rectangle((920,513,1009,530),radius=6,fill=GREEN)


def lab_premium_art(im):
    d = ImageDraw.Draw(im)
    field = "#232E24"
    d.rectangle((864,0,1280,720),fill=field)
    # A membership pass, not a payment card or a mock invoice.
    d.line([(864,140),(1280,140)],fill="#58604C",width=2)
    d.line([(864,583),(1280,583)],fill="#58604C",width=2)
    d.rounded_rectangle((919,183,1237,557),radius=24,fill="#101A16")
    d.rounded_rectangle((904,168,1222,542),radius=24,fill=GOLD)
    d.rounded_rectangle((918,182,1208,528),radius=15,outline="#BA9C67",width=3)
    for x in range(938,1190,22):
        d.line([(x,453),(x+12,453)],fill="#86744C",width=4)
    d.ellipse((889,438,919,468),fill=field)
    d.ellipse((1207,438,1237,468),fill=field)
    icon = glyph("premium","#293329",244)
    im.paste(icon,(941,188),icon)
    d.rounded_rectangle((1013,489,1113,501),radius=6,fill="#806E49")


def lab_safety_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D2E0E2")
    # A clear action checklist; particular rows carry no real result or score.
    d.rounded_rectangle((912,183,1211,575),radius=28,fill="#AEC4C8")
    d.rounded_rectangle((900,171,1199,563),radius=28,fill="#315460")
    d.rounded_rectangle((916,192,1183,546),radius=15,fill="#FAFCF9")
    d.rounded_rectangle((988,159,1111,218),radius=13,fill="#315460")
    d.rounded_rectangle((1023,176,1076,188),radius=6,fill="#ADC7C7")
    for i,y in enumerate((253,347,441)):
        d.rounded_rectangle((943,y,998,y+55),radius=8,outline="#3F7964",width=5)
        if i < 2:
            d.line([(954,y+26),(969,y+41),(988,y+14)],fill="#285E4E",width=8,joint="curve")
        d.rounded_rectangle((1020,y+7,1155,y+18),radius=5,fill="#315460")
        d.rounded_rectangle((1020,y+29,1113,y+38),radius=4,fill="#8FA7AA")


def lab_verdict_art(im, name):
    bg, panel, accent, _ = VERDICT_COLORS[name]
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill=panel)
    g = Glyph(376)
    if name == "safe":
        # A neutral inspection lens, not a shield or certification check mark.
        g.circle(106,106,76,accent,12)
        g.line([(160,160),(220,220)],accent,18)
        g.line([(78,106),(134,106)],accent,10)
    elif name == "warning":
        g.poly([(128,30),(239,226),(17,226)],accent)
        g.line([(128,94),(128,150)],bg,15)
        g.circle(128,184,9,bg)
    else:
        g.poly([(81,22),(175,22),(234,81),(234,175),(175,234),(81,234),(22,175),(22,81)],accent)
        g.line([(91,91),(165,165)],bg,16)
        g.line([(165,91),(91,165)],bg,16)
    icon = g.finish()
    im.paste(icon,(884,172),icon)


def lab_link_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#CDE1D4")
    # Abstract address field: no live address, destination preview or scan result.
    d.rounded_rectangle((894,243,1250,486),radius=24,fill="#A0BAA7")
    d.rounded_rectangle((886,231,1242,474),radius=24,fill="#1D3329")
    for x in (918,946,974):
        d.ellipse((x,255,x+12,267),fill="#91AF9D")
    d.line([(914,291),(1214,291)],fill="#4B6A59",width=3)
    d.rounded_rectangle((914,316,1214,433),radius=18,fill="#E9F3E9")
    icon = glyph("link",GREEN,102)
    im.paste(icon,(922,323),icon)
    d.rounded_rectangle((1038,350,1182,363),radius=6,fill="#345D4E")
    d.rounded_rectangle((1038,379,1149,390),radius=5,fill="#96ADA0")


def lab_scam_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D0DED6")
    # Abstract message bubbles, deliberately without sender names or actual text.
    d.rounded_rectangle((898,203,1164,395),radius=24,fill="#386051")
    d.polygon([(922,382),(922,433),(978,390)],fill="#386051")
    for y,end in ((249,1128),(284,1073),(319,1101)):
        d.rounded_rectangle((932,y,end,y+13),radius=6,fill="#BCD8C6")
    d.rounded_rectangle((970,337,1244,529),radius=24,fill="#A4BDAF")
    d.polygon([(1168,519),(1217,565),(1217,505)],fill="#A4BDAF")
    d.rounded_rectangle((960,326,1234,518),radius=24,fill="#FAFCF4")
    d.polygon([(1158,506),(1207,554),(1207,495)],fill="#FAFCF4")
    for y,end in ((372,1196),(407,1140),(442,1176)):
        d.rounded_rectangle((994,y,end,y+13),radius=6,fill="#386051")


def lab_settings_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D2E2D8")
    # Three oversized physical controls, with no claimed current preferences.
    for y,x in ((244,980),(360,1156),(476,1037)):
        d.rounded_rectangle((918,y-8,1226,y+8),radius=8,fill="#547B68")
        d.ellipse((x-34,y-34,x+34,y+34),fill="#244336")
        d.ellipse((x-21,y-21,x+21,y+21),fill=LAB_ACCENT)


def lab_privacy_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#C7D9CD")
    # A closed records folder without a lock, seal or encryption claim.
    d.rounded_rectangle((906,238,1250,520),radius=24,fill="#A0BAA9")
    d.rounded_rectangle((891,226,1235,505),radius=24,fill="#335A48")
    d.rounded_rectangle((908,186,1055,260),radius=17,fill="#335A48")
    d.rounded_rectangle((891,273,1235,505),radius=24,fill="#90BDA1")
    d.rounded_rectangle((923,315,1203,323),radius=4,fill="#66947D")
    d.rounded_rectangle((923,369,1067,438),radius=10,fill="#FAFCF4")
    d.rounded_rectangle((939,389,1046,397),radius=4,fill="#335A48")
    d.rounded_rectangle((939,409,1003,416),radius=3,fill="#8FA89A")


def lab_guide_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#CFDCDE")
    # Open printed guide, distinguished from the safety action checklist.
    cover = [(891,220),(981,220),(1037,234),(1065,251),(1093,234),
             (1149,220),(1239,220),(1239,510),(1149,510),(1093,524),
             (1065,541),(1037,524),(981,510),(891,510)]
    d.polygon([(x+7,y+9) for x,y in cover],fill="#A6BBC0")
    d.polygon(cover,fill="#315460")
    left = [(904,198),(986,198),(1032,212),(1065,231),(1065,520),
            (1032,501),(986,487),(904,487)]
    right = [(1065,231),(1098,212),(1144,198),(1226,198),(1226,487),
             (1144,487),(1098,501),(1065,520)]
    d.polygon(left,fill="#FAFCF4")
    d.polygon(right,fill="#F2F6F0")
    d.line([(1065,232),(1065,518)],fill="#9EAFAE",width=3)
    d.polygon([(1155,198),(1184,198),(1184,275),(1169,263),(1155,275)],fill="#76A58B")
    for y,end in ((274,1034),(312,1015),(350,1034),(388,999)):
        d.rounded_rectangle((924,y,end,y+10),radius=5,fill="#315460")
    for y,end in ((317,1204),(355,1191),(393,1204)):
        d.rounded_rectangle((1095,y,end,y+10),radius=5,fill="#315460")


def lab_about_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D8E5DC")
    # A quiet, open information symbol instead of a badge or fake project ID.
    d.ellipse((924,212,1220,508),fill="#335A48")
    d.ellipse((1053,269,1091,307),fill="#F0F6E9")
    d.rounded_rectangle((1054,334,1090,423),radius=6,fill="#F0F6E9")
    d.rounded_rectangle((1038,419,1106,433),radius=7,fill="#F0F6E9")


def lab_connect_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#CCDCD1")
    # One message and an abstract alert symbol, not a live conversation/result.
    d.rounded_rectangle((897,224,1215,440),radius=27,fill="#335A48")
    d.polygon([(922,426),(922,486),(985,436)],fill="#335A48")
    for y,end in ((274,1176),(310,1106),(346,1150)):
        d.rounded_rectangle((937,y,end,y+13),radius=6,fill="#C2DDCE")
    d.ellipse((1111,357,1251,497),fill="#E9CB92",outline="#FAFCF4",width=8)
    d.rounded_rectangle((1172,385,1190,435),radius=9,fill="#745019")
    d.ellipse((1172,447,1190,465),fill="#745019")


def lab_lang_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D2E2D9")
    icon = glyph("lang",GREEN,376)
    im.paste(icon,(884,172),icon)


def lab_referral_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#23372C")
    # Two people in the open field; no reward amount or referral claim is implied.
    icon = glyph("campaign_referral",LAB_ACCENT,390)
    im.paste(icon,(875,165),icon)


def lab_news_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D4E1D9")
    # Abstract newsletter with a masthead and columns, no invented headlines.
    d.rounded_rectangle((909,182,1236,541),radius=15,fill="#9EBBAA")
    d.rounded_rectangle((895,166,1222,525),radius=15,fill="#FAFCF4")
    d.rounded_rectangle((922,198,1195,222),radius=7,fill="#285448")
    d.line([(922,244),(1195,244)],fill="#B7CBBE",width=3)
    d.rounded_rectangle((922,266,1058,384),radius=9,fill="#CEE3D5")
    d.polygon([(928,376),(957,334),(986,361),(1023,315),(1052,376)],fill="#7FA58E")
    for y,end in ((271,1191),(300,1174),(329,1192),(358,1158)):
        d.rounded_rectangle((1080,y,end,y+10),radius=5,fill="#335A48")
    for y in (414,443,472):
        d.rounded_rectangle((922,y,1048,y+10),radius=5,fill="#335A48")
        d.rounded_rectangle((1080,y,1195,y+10),radius=5,fill="#335A48")


def lab_daily_art(im):
    d = ImageDraw.Draw(im)
    d.rectangle((864,0,1280,720),fill="#D0DFE2")
    # A date-neutral calendar illustration; no real date or completed task shown.
    d.rounded_rectangle((919,180,1231,549),radius=24,fill="#A7BBC1")
    d.rounded_rectangle((906,166,1218,535),radius=24,fill="#FAFCF4")
    d.rounded_rectangle((906,166,1218,259),radius=24,fill="#315460")
    d.rectangle((906,235,1218,259),fill="#315460")
    for x in (972,1152):
        d.rounded_rectangle((x-11,149,x+11,220),radius=11,fill="#91B0B3")
    cx,cy,r = 1062,394,53
    d.ellipse((cx-r,cy-r,cx+r,cy+r),fill="#7FA68C")
    for i in range(8):
        angle = math.pi*i/4
        p1 = (round(cx+math.cos(angle)*73),round(cy+math.sin(angle)*73))
        p2 = (round(cx+math.cos(angle)*99),round(cy+math.sin(angle)*99))
        d.line([p1,p2],fill="#315460",width=9)


def lab_banner(lang, name):
    dark = name in ("menu", "premium", "campaign_referral")
    accent = GOLD if name == "premium" else LAB_ACCENT
    bg = (LAB_DARK if dark else "#DDE9D8" if name == "history"
          else "#E7EDF0" if name in ("safety", "guide", "campaign_daily")
          else "#E5EDEA" if name in ("scam", "connect") else "#E5EDE5" if name == "privacy" else PAPER)
    title_color = WHITE if dark else INK
    description_color = "#D2DED1" if dark else "#3B515A" if name == "safety" else "#3A4B40"
    rule = ("#41584A" if dark else "#ACBDA9" if name == "history"
            else "#A9BCC2" if name in ("safety", "guide", "campaign_daily")
            else "#ACBDB3" if name in ("scam", "privacy", "connect") else RULE)
    if name in VERDICT_COLORS:
        bg, _, title_color, rule = VERDICT_COLORS[name]
        description_color = INK
    im = Image.new("RGB",(1280,720),bg)
    if name in VERDICT_COLORS:
        lab_verdict_art(im,name)
    else:
        {"menu": lab_menu_art, "file": lab_file_art, "history": lab_history_art,
         "premium": lab_premium_art, "safety": lab_safety_art,
         "link": lab_link_art, "scam": lab_scam_art, "settings": lab_settings_art,
         "privacy": lab_privacy_art, "guide": lab_guide_art, "about": lab_about_art,
         "connect": lab_connect_art, "lang": lab_lang_art, "campaign_daily": lab_daily_art,
         "campaign_news": lab_news_art, "campaign_referral": lab_referral_art}[name](im)
    d = ImageDraw.Draw(im)
    left = 64
    d.rounded_rectangle((left,40,left+62,102),radius=15,fill=accent if dark else INK)
    icon = glyph("menu",INK if dark else LAB_ACCENT,49)
    im.paste(icon,(left+7,46),icon)
    d.text((left+80,71),BRAND,font=font(46,True),fill=title_color,anchor="lm")
    d.line([(left,132),(780,132)],fill=rule,width=2)

    title, sub, footer = COPY[lang][name]
    lines = title.splitlines()
    tf = fit(d,lines,744,100,min_size=76)
    for i,line in enumerate(lines):
        tc = accent if dark and i==1 else title_color
        d.text((left,175+i*114),line,font=tf,fill=tc,anchor="lt")
    sub_font = font(42,name == "safe")
    for i,line in enumerate(wrap(d,sub,sub_font,732)):
        d.text((left,439+i*54),line,font=sub_font,fill=description_color,anchor="lt")
    d.line([(left,608),(780,608)],fill=rule,width=2)
    footer = footer.replace("  /  ","  ·  ")
    f = fit(d,[footer],724,36,min_size=30)
    footer_color = accent if dark else title_color if name in VERDICT_COLORS else INK
    d.text((left,655),footer,font=f,fill=footer_color,anchor="lm")
    return im


def save_banner(path, lang, name):
    im = banner(lang,name)
    if name not in LAB_SCREENS:
        im.save(path,quality=90,subsampling=0,optimize=True)
        return
    # Keep crisp letter edges (4:4:4 chroma) at a compact Telegram size.
    for quality in (94,92,90,88,86):
        encoded = BytesIO()
        im.save(encoded,format="JPEG",quality=quality,subsampling=0,optimize=True)
        if encoded.tell() <= 100_000:
            path.write_bytes(encoded.getvalue())
            return
    raise ValueError(f"{path} exceeds the 100 KB cover budget")


def banner(lang, name):
    if name in LAB_SCREENS:
        return lab_banner(lang,name)
    bg, accent, title_color = THEMES.get(name, (PAPER, INK, INK))
    dark = name in {"menu", "premium", "campaign_referral"}
    d_color = "#D7E2D6" if dark else MUTED
    rule = "#496053" if dark else RULE
    brand_color = WHITE if dark else INK
    im = Image.new("RGB",(1280,720),bg)
    d = ImageDraw.Draw(im)
    title, sub, footer = COPY[lang][name]
    left, right = 64, 1216
    # The filled A-shield and wordmark are a unified brand signature.
    d.rounded_rectangle((64,38,124,98),radius=15,fill=MINT if dark else INK)
    icon = glyph("menu", INK if dark else MINT,47)
    im.paste(icon,(71,44),icon)
    d.text((141,68),BRAND,font=font(43,True),fill=brand_color,anchor="lm")
    # A small restrained signal line is repeated across all screens.
    d.rounded_rectangle((right-10,63,right,73),radius=2,fill=accent if dark else title_color)
    d.text((right-22,68),SECTION[lang],font=font(25,True),fill=d_color,anchor="rm")
    d.line([(left,122),(right,122)],fill=rule,width=2)
    # Oversized type with a single quiet accent on the hero screen.
    ts = title.splitlines()
    tf = fit(d,ts,740,86,min_size=66)
    for i,line in enumerate(ts):
        tc = MINT if name in {"menu", "campaign_referral"} and i==1 else title_color
        d.text((left,164+i*103),line,font=tf,fill=tc,anchor="lt")
    sub_font = font(39)
    sub_lines = wrap(d,sub,sub_font,732)
    for i,line in enumerate(sub_lines):
        d.text((left,407+i*51),line,font=sub_font,fill=d_color,anchor="lt")
    stamp(im,(832,154,1209,578),name,accent)
    d.line([(left,618),(right,618)],fill=rule,width=2)
    # One information line (no tiny faux-buttons or decorative microcopy).
    f = fit(d,[footer],1040,32,min_size=28)
    d.rounded_rectangle((left,645,left+6,677),radius=2,fill=accent if dark else title_color)
    d.text((left+22,661),footer,font=f,fill=title_color,anchor="lm")
    return im


def avatar():
    # The bold, negative-space A reads clearly inside Telegram's 40px crop.
    im = Image.new("RGB",(1024,1024),INK)
    d = ImageDraw.Draw(im)
    d.ellipse((86,86,938,938),outline="#2E4538",width=5)
    icon = glyph("menu",MINT,828)
    im.paste(icon,(98,98),icon)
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
    icon = glyph(target,INK if target=="menu" else WHITE,round(335*scale))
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
    p.add_argument("--screens",nargs="+",choices=SCREENS,
                   help="Generate only these localized covers; leave avatar and stickers unchanged")
    args = p.parse_args()
    out = args.output
    print("Fonts:", *font_paths())
    assert all(tuple(items) == SCREENS for items in COPY.values())
    selected = tuple(dict.fromkeys(args.screens)) if args.screens else SCREENS
    for lang in COPY:
        (out/lang).mkdir(parents=True,exist_ok=True)
        for name in selected:
            save_banner(out/lang/f"{name}.jpg",lang,name)
    if args.screens:
        print(f"Rendered {len(COPY)*len(selected)} banners to {out}")
        return
    avatar().save(out/"avatar.jpg",quality=94,subsampling=0,optimize=True)
    if not args.skip_stickers:
        (out/"stickers").mkdir(parents=True,exist_ok=True)
        for name in STICKERS:
            sticker_webm(name,out)
    print(f"Rendered {len(COPY)*len(SCREENS)} banners and avatar to {out}")


if __name__ == "__main__":
    main()
