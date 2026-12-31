"""Render AntiScam's localized media without a browser, network or AI imagery.

Usage: python tools/design.py [--output assets] [--skip-stickers]
Requires Pillow, Inter (regular + bold; see font_paths), and ffmpeg with libvpx-vp9
for transparent video stickers. Set ANTISCAM_FONT_DIR for a custom font location.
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
        "link": ("Проверка\nссылок", "Узнайте о рисках до перехода на сайт.", "Домен  /  SSL  /  Редиректы"),
        "file": ("Проверка\nфайлов", "Проверьте подозрительный файл перед открытием.", "APK  /  EXE  /  Архивы"),
        "connect": ("Защита\nчатов", "Предупреждения об опасных сообщениях.", "Личные чаты  /  Группы"),
        "guide": ("Гид по\nзащите", "Распознавайте обман и защищайте аккаунт.", "Правила безопасности"),
        "history": ("История\nпроверок", "Все ваши проверки в одном месте.", "Результаты  /  Статистика"),
        "premium": ("AntiScam\nPremium", "Безлимитные проверки и подробные отчёты.", "Защита чатов 24/7"),
        "lang": ("Выберите\nязык", "Настройте язык интерфейса.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явных угроз\nне найдено", "Результат не гарантирует безопасность.", "Сохраняйте осторожность"),
        "warning": ("Есть признаки\nриска", "Проверьте отправителя и содержимое.", "Не спешите открывать"),
        "danger": ("Высокий\nриск", "Не открывайте и не вводите данные.", "Не доверяйте содержимому"),
        "safety": ("Центр\nбезопасности", "Что делать, если вы столкнулись с мошенничеством.", "Инструкции  /  Действия"),
        "settings": ("Настройки\nбота", "Выберите язык и управляйте настройками.", "Язык  /  Приватность"),
        "scam": ("Проверка\nсообщений", "Отправьте подозрительный текст для проверки.", "Признаки мошенничества"),
        "privacy": ("Данные и\nприватность", "Информация о данных и управление ими.", "Ваши данные  /  История"),
        "about": ("О проекте\nAntiScam", "Информация о проекте и его авторах.", "Команда  /  Контакты"),
        "campaign_referral": ("Пригласите\nдрузей", "Помогите близким вовремя заметить обман.", "Поделитесь AntiScam"),
        "campaign_news": ("Новости\nAntiScam", "Обновления, полезные функции и советы по безопасности.", "Что нового"),
        "campaign_daily": ("Совет\nдня", "Проверяйте отправителя и детали, прежде чем действовать.", "Безопасность каждый день"),
    },
    "en": {
        "menu": ("Check first.\nStay safer.", "Check links, files, QR codes and suspicious messages.", "Links  /  Files  /  QR  /  Text"),
        "link": ("Link\ncheck", "Look for risks before visiting a website.", "Domain  /  SSL  /  Redirects"),
        "file": ("File\ncheck", "Check suspicious files before opening them.", "APK  /  EXE  /  Archives"),
        "connect": ("Chat\nprotection", "Warnings about potentially harmful messages.", "Private chats  /  Groups"),
        "guide": ("Safety\nguide", "Spot scams and protect your account.", "Safety tips"),
        "history": ("Check\nhistory", "All your checks in one place.", "Results  /  Statistics"),
        "premium": ("AntiScam\nPremium", "Unlimited checks and detailed reports.", "Chat protection 24/7"),
        "lang": ("Choose a\nlanguage", "Set the language of your interface.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("No obvious\nthreats found", "A clean result cannot guarantee safety.", "Stay alert"),
        "warning": ("Signs of\nrisk", "Verify the sender and the content.", "Pause before opening"),
        "danger": ("High\nrisk", "Do not open or enter any personal data.", "Do not trust the content"),
        "safety": ("Safety\ncenter", "What to do if you encounter a scam.", "Instructions  /  Next steps"),
        "settings": ("Bot\nsettings", "Set the language and manage your preferences.", "Language  /  Privacy"),
        "scam": ("Message\ncheck", "Send suspicious text for a review.", "Scam indicators"),
        "privacy": ("Data and\nprivacy", "Learn about your data and manage it.", "Your data  /  History"),
        "about": ("About\nAntiScam", "Learn about the project and its creators.", "Team  /  Contacts"),
        "campaign_referral": ("Invite your\nfriends", "Help loved ones spot scams before they act.", "Share AntiScam"),
        "campaign_news": ("AntiScam\nnews", "Updates, useful tools and safety advice.", "What's new"),
        "campaign_daily": ("Tip of\nthe day", "Verify the sender and details before taking action.", "Everyday digital safety"),
    },
    "uk": {
        "menu": ("Перевіряйте.\nНе ризикуйте.", "Посилання, файли, QR-коди й підозрілі повідомлення.", "Посилання  /  Файли  /  QR  /  Текст"),
        "link": ("Перевірка\nпосилань", "Дізнайтеся про ризики до відвідування сайту.", "Домен  /  SSL  /  Редиректи"),
        "file": ("Перевірка\nфайлів", "Перевірте підозрілий файл перед відкриттям.", "APK  /  EXE  /  Архіви"),
        "connect": ("Захист\nчатів", "Попередження про небезпечні повідомлення.", "Особисті чати  /  Групи"),
        "guide": ("Гід із\nзахисту", "Розпізнавайте обман і захищайте акаунт.", "Правила безпеки"),
        "history": ("Історія\nперевірок", "Усі ваші перевірки в одному місці.", "Результати  /  Статистика"),
        "premium": ("AntiScam\nPremium", "Необмежені перевірки та детальні звіти.", "Захист чатів 24/7"),
        "lang": ("Оберіть\nмову", "Налаштуйте мову інтерфейсу.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Явних загроз\nне виявлено", "Результат не гарантує безпеку.", "Залишайтеся уважними"),
        "warning": ("Є ознаки\nризику", "Перевірте відправника і вміст.", "Не поспішайте відкривати"),
        "danger": ("Високий\nризик", "Не відкривайте і не вводьте дані.", "Не довіряйте вмісту"),
        "safety": ("Центр\nбезпеки", "Що робити, якщо ви зіткнулися із шахрайством.", "Інструкції  /  Дії"),
        "settings": ("Налаштування\nбота", "Оберіть мову та керуйте налаштуваннями.", "Мова  /  Приватність"),
        "scam": ("Перевірка\nповідомлень", "Надішліть підозрілий текст на перевірку.", "Ознаки шахрайства"),
        "privacy": ("Дані та\nприватність", "Інформація про дані та керування ними.", "Ваші дані  /  Історія"),
        "about": ("Про проєкт\nAntiScam", "Інформація про проєкт і його авторів.", "Команда  /  Контакти"),
        "campaign_referral": ("Запросіть\nдрузів", "Допоможіть близьким вчасно помітити обман.", "Поділіться AntiScam"),
        "campaign_news": ("Новини\nAntiScam", "Оновлення, корисні функції та поради з безпеки.", "Що нового"),
        "campaign_daily": ("Порада\nдня", "Перевіряйте відправника й деталі, перш ніж діяти.", "Безпека щодня"),
    },
    "es": {
        "menu": ("Revisa antes.\nEvita riesgos.", "Revisa enlaces, archivos, QR y mensajes sospechosos.", "Enlaces  /  Archivos  /  QR  /  Texto"),
        "link": ("Revisión de\nenlaces", "Busca riesgos antes de visitar una web.", "Dominio  /  SSL  /  Redirecciones"),
        "file": ("Revisión de\narchivos", "Revisa los archivos sospechosos antes de abrirlos.", "APK  /  EXE  /  Archivos"),
        "connect": ("Protección\nde chats", "Avisos sobre mensajes potencialmente dañinos.", "Chats privados  /  Grupos"),
        "guide": ("Guía de\nseguridad", "Detecta estafas y protege tu cuenta.", "Consejos de seguridad"),
        "history": ("Historial de\nrevisiones", "Todas tus revisiones en un mismo lugar.", "Resultados  /  Estadísticas"),
        "premium": ("AntiScam\nPremium", "Revisiones sin límite e informes detallados.", "Protección de chats 24/7"),
        "lang": ("Elige un\nidioma", "Configura el idioma de la interfaz.", "RU  /  EN  /  UA  /  ES"),
        "safe": ("Sin amenazas\nevidentes", "Un resultado limpio no garantiza la seguridad.", "Mantén la atención"),
        "warning": ("Señales de\nriesgo", "Verifica el remitente y el contenido.", "No lo abras todavía"),
        "danger": ("Riesgo\nalto", "No lo abras ni introduzcas tus datos.", "No confíes en el contenido"),
        "safety": ("Centro de\nseguridad", "Qué hacer si te encuentras con una estafa.", "Instrucciones  /  Pasos"),
        "settings": ("Ajustes\ndel bot", "Elige el idioma y gestiona las preferencias.", "Idioma  /  Privacidad"),
        "scam": ("Revisión de\nmensajes", "Envía un texto sospechoso para revisarlo.", "Indicios de estafa"),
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


def banner(lang, name):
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
