"""Перерисовывает маскота, картинки, стикеры и аватарку в assets/.

pip install playwright imageio-ffmpeg && playwright install chromium
python tools/design.py
"""
import math
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "assets"
ACCENT = {"blue": "#4f8cff", "cyan": "#22d3ee", "violet": "#a78bfa", "pink": "#f472b6",
          "teal": "#2dd4bf", "green": "#34d399", "amber": "#fbbf24", "red": "#fb5a5a"}

DEFS = """<defs>
<linearGradient id="shell" x1="0" y1="0" x2="0.6" y2="1"><stop offset="0" stop-color="#fff"/>
<stop offset=".55" stop-color="#dbe6ff"/><stop offset="1" stop-color="#8fa6e0"/></linearGradient>
<linearGradient id="visor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1b2450"/>
<stop offset="1" stop-color="#070b1d"/></linearGradient>
<linearGradient id="accent" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--a)"/>
<stop offset="1" stop-color="#5b4bdb"/></linearGradient>
<radialGradient id="shine" cx=".3" cy=".2" r=".7"><stop offset="0" stop-color="#fff" stop-opacity=".9"/>
<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
<filter id="glow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="5" result="b"/>
<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="drop" x="-30%" y="-30%" width="160%" height="170%">
<feDropShadow dx="0" dy="10" stdDeviation="9" flood-color="#050816" flood-opacity=".45"/></filter></defs>"""


def eyes(mood):
    c = 'style="stroke:var(--a);fill:none" stroke-width="13" stroke-linecap="round"'
    path = {
        "happy": "M143 172 q19 -26 38 0 M219 172 q19 -26 38 0",
        "alarm": "M145 148 l32 32 M177 148 l-32 32 M223 148 l32 32 M255 148 l-32 32",
        "worried": "M145 150 l34 -10 M221 140 l34 10 M162 168 v8 M238 168 v8",
        "wink": "M162 152 v26 M219 170 q19 -22 38 0",
    }.get(mood, "M162 152 v24 M238 152 v24")
    return f'<path d="{path}" {c}/>'


def mouth(mood):
    path = {"happy": "M180 196 q20 18 40 0", "wink": "M180 196 q20 18 40 0",
            "worried": "M180 204 q10 -10 20 0 t20 0", "alarm": "M184 206 q16 -18 32 0 z"}
    return (f'<path d="{path.get(mood, "M186 200 h28")}" style="stroke:var(--a);fill:none" '
            'stroke-width="7" stroke-linecap="round"/>')


def hand(x, y, angle=0):
    return (f'<g transform="translate({x} {y}) rotate({angle})" filter="url(#drop)">'
            '<ellipse rx="27" ry="31" fill="url(#shell)"/>'
            '<ellipse cx="-19" cy="6" rx="10" ry="15" fill="url(#shell)"/></g>')


def prop(kind, t):
    wave = math.sin(2 * math.pi * t)
    if kind == "wave":
        return hand(72, 300, 10) + hand(340, 215 + wave * 6, 12 + wave * 22)
    if kind == "magnifier":
        x, y = 296 + wave * 22, 268 + math.cos(2 * math.pi * t) * 14
        return (hand(78, 298, 10) +
                f'<g filter="url(#drop)"><path d="M{x+30} {y+30} l34 36" stroke="#5b4bdb" stroke-width="22" stroke-linecap="round"/>'
                f'<circle cx="{x}" cy="{y}" r="43" fill="#9be7ff" fill-opacity=".35" stroke="#eef3ff" stroke-width="14"/>'
                f'<path d="M{x-24} {y-8} q6 -18 24 -20" stroke="#fff" stroke-width="7" fill="none" stroke-linecap="round"/></g>'
                + hand(x + 55, y + 62, -35))
    if kind == "shield":
        return (hand(330, 290 + wave * 4, -10) +
                f'<g transform="translate(76 {278 + wave * 5})" filter="url(#drop)">'
                '<path d="M0 -58 L52 -38 Q50 34 0 66 Q-50 34 -52 -38Z" fill="url(#accent)" stroke="#fff" stroke-width="8" stroke-linejoin="round"/>'
                '<path d="M-21 0 l15 16 l29 -32" stroke="#fff" stroke-width="12" fill="none" stroke-linecap="round" stroke-linejoin="round"/></g>'
                + hand(38, 290 + wave * 5, 20))
    if kind in ("stop", "bang"):
        return (hand(68, 250 - wave * 10, -25) +
                f'<g transform="translate(322 268) scale({1 + .08 * wave})" filter="url(#drop)">'
                '<path d="M0 -56 L56 44 Q60 54 48 54 L-48 54 Q-60 54 -56 44Z" fill="url(#accent)" stroke="#fff" stroke-width="8" stroke-linejoin="round"/>'
                '<path d="M0 -20 v34" stroke="#fff" stroke-width="13" stroke-linecap="round"/><circle cy="34" r="8" fill="#fff"/></g>')
    if kind == "crown":
        return (hand(72, 300, 10) + hand(332, 284 + wave * 6, -20) +
                f'<g transform="translate(200 {62 + wave * 3}) rotate(-6)" filter="url(#drop)">'
                '<path d="M-58 16 L-66 -40 L-28 -12 L0 -52 L28 -12 L66 -40 L58 16Z" fill="#ffc93c" stroke="#fff" stroke-width="7" stroke-linejoin="round"/>'
                '<circle cy="-4" r="8" fill="#fff"/></g>')
    if kind == "heart":
        s = 1 + .12 * max(0, math.sin(4 * math.pi * t))
        return (f'<g transform="translate(200 325) scale({s})" filter="url(#drop)">'
                '<path d="M0 30 C-62 -8 -38 -52 0 -24 C38 -52 62 -8 0 30Z" fill="#ff5c8a" stroke="#fff" stroke-width="6"/></g>'
                + hand(132, 322, 45) + hand(268, 322, -45))
    return ""


def mascot(mood="normal", kind="", color="blue", t=0.0):
    bob = math.sin(2 * math.pi * t) * 7
    blink = .12 if .44 < t < .52 and mood in ("normal", "worried") else 1
    return f"""<svg viewBox="0 0 400 420" style="--a:{ACCENT[color]}" xmlns="http://www.w3.org/2000/svg">{DEFS}
<ellipse cx="200" cy="398" rx="{106 - bob}" ry="13" fill="#050816" opacity=".35"/>
<g transform="translate(0 {bob})">
<path d="M200 66 v-30" stroke="#b9c8f5" stroke-width="9" stroke-linecap="round"/>
<circle cx="200" cy="30" r="{11 + 3 * math.sin(4 * math.pi * t)}" style="fill:var(--a)" filter="url(#glow)"/>
<path d="M132 250 h136 q26 0 24 40 q-6 84 -92 84 t-92 -84 q-2 -40 24 -40Z" fill="url(#shell)" filter="url(#drop)"/>
<path d="M200 270 l34 13 q-2 41 -34 62 q-32 -21 -34 -62Z" fill="url(#accent)"/>
<path d="M186 306 l11 12 l20 -23" stroke="#fff" stroke-width="8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
<rect x="66" y="132" width="36" height="72" rx="17" fill="url(#accent)"/>
<rect x="298" y="132" width="36" height="72" rx="17" fill="url(#accent)"/>
<rect x="84" y="62" width="232" height="200" rx="84" fill="url(#shell)" filter="url(#drop)"/>
<ellipse cx="155" cy="94" rx="58" ry="24" fill="url(#shine)"/>
<rect x="112" y="108" width="176" height="122" rx="52" fill="url(#visor)"/>
<path d="M130 134 q12 -16 34 -17" stroke="#fff" stroke-opacity=".25" stroke-width="7" fill="none" stroke-linecap="round"/>
<g transform="translate(0 {164 * (1 - blink)}) scale(1 {blink})">{eyes(mood)}</g>
{mouth(mood)}
<ellipse cx="135" cy="200" rx="11" ry="7" style="fill:var(--a)" opacity=".45"/>
<ellipse cx="265" cy="200" rx="11" ry="7" style="fill:var(--a)" opacity=".45"/>
{prop(kind, t)}
</g></svg>"""


# имя картинки: (цвет, настроение, предмет)
SCREENS = {
    "menu": ("blue", "happy", "wave"), "link": ("cyan", "normal", "magnifier"),
    "file": ("violet", "normal", "magnifier"), "connect": ("pink", "wink", "shield"),
    "guide": ("teal", "happy", "shield"), "history": ("violet", "wink", "wave"),
    "premium": ("amber", "wink", "crown"),
    "lang": ("blue", "happy", "heart"), "safe": ("green", "happy", "heart"),
    "warning": ("amber", "worried", "bang"), "danger": ("red", "alarm", "stop"),
}

# стикеры: имя -> (цвет, настроение, предмет)
STICKERS = {
    "hello": ("blue", "happy", "wave"), "scan": ("cyan", "normal", "magnifier"),
    "safe": ("green", "happy", "heart"), "warning": ("amber", "worried", "bang"),
    "danger": ("red", "alarm", "stop"), "guard": ("teal", "wink", "shield"),
}

# подписи на картинках: (заголовок, пояснение, метки через |)
COPY = {
    "ru": {
        "menu": ("Ваш личный<br>защитник", "Проверяю ссылки, файлы и QR-коды", "Фишинг|Вирусы|Скам"),
        "link": ("Проверка<br>ссылок", "Заглядываю внутрь, чтобы не пришлось вам", "Домен|SSL|Редиректы"),
        "file": ("Проверка<br>файлов", "Ловлю программы под видом документов", "APK|EXE|Архивы"),
        "connect": ("Защита<br>ваших чатов", "Предупрежу, если пришлют опасное", "Личные|Группы"),
        "guide": ("Гид по<br>защите", "Как не отдать аккаунт мошенникам", "Простые правила"),
        "history": ("История<br>проверок", "Всё, что мы проверили вместе", "Статистика"),
        "premium": ("Link Guard<br>Premium", "Полная защита без ограничений", "Безлимит|Чаты 24/7|Отчёты"),
        "lang": ("Выберите<br>язык", "Choose your language", "RU|EN|UA|ES"),
        "safe": ("Всё<br>спокойно", "Явных угроз не найдено", "Но будьте внимательны"),
        "warning": ("Будьте<br>осторожны", "Есть подозрительные признаки", "Проверьте отправителя"),
        "danger": ("Опасно!", "Не открывайте и не вводите данные", "Не переходите"),
    },
    "en": {
        "menu": ("Your personal<br>guardian", "I check links, files and QR codes", "Phishing|Malware|Scams"),
        "link": ("Link<br>check", "I look inside so you do not have to", "Domain|SSL|Redirects"),
        "file": ("File<br>check", "I catch programs posing as documents", "APK|EXE|Archives"),
        "connect": ("Protect<br>your chats", "I warn you when something is off", "Private|Groups"),
        "guide": ("Safety<br>guide", "Keep your account away from scammers", "Simple rules"),
        "history": ("Check<br>history", "Everything we have checked together", "Statistics"),
        "premium": ("Link Guard<br>Premium", "Full protection with no limits", "Unlimited|Chats 24/7|Reports"),
        "lang": ("Choose<br>language", "Выберите язык", "RU|EN|UA|ES"),
        "safe": ("All<br>clear", "No obvious threats found", "Stay attentive"),
        "warning": ("Be<br>careful", "There are suspicious signs", "Check the sender"),
        "danger": ("Danger!", "Do not open it or enter any data", "Do not click"),
    },
    "uk": {
        "menu": ("Ваш особистий<br>захисник", "Перевіряю посилання, файли та QR-коди", "Фішинг|Віруси|Скам"),
        "link": ("Перевірка<br>посилань", "Зазираю всередину замість вас", "Домен|SSL|Редиректи"),
        "file": ("Перевірка<br>файлів", "Ловлю програми під виглядом документів", "APK|EXE|Архіви"),
        "connect": ("Захист<br>ваших чатів", "Попереджу, якщо надішлють небезпечне", "Особисті|Групи"),
        "guide": ("Гід із<br>захисту", "Як не віддати акаунт шахраям", "Прості правила"),
        "history": ("Історія<br>перевірок", "Усе, що ми перевірили разом", "Статистика"),
        "premium": ("Link Guard<br>Premium", "Повний захист без обмежень", "Безліміт|Чати 24/7|Звіти"),
        "lang": ("Оберіть<br>мову", "Choose your language", "RU|EN|UA|ES"),
        "safe": ("Усе<br>спокійно", "Явних загроз не знайдено", "Але будьте уважні"),
        "warning": ("Будьте<br>обережні", "Є підозрілі ознаки", "Перевірте відправника"),
        "danger": ("Небезпека!", "Не відкривайте і не вводьте дані", "Не переходьте"),
    },
    "es": {
        "menu": ("Tu guardián<br>personal", "Reviso enlaces, archivos y códigos QR", "Phishing|Virus|Estafas"),
        "link": ("Revisar<br>enlaces", "Miro dentro para que no tengas que hacerlo tú", "Dominio|SSL|Redirecciones"),
        "file": ("Revisar<br>archivos", "Detecto programas disfrazados de documentos", "APK|EXE|ZIP"),
        "connect": ("Protege<br>tus chats", "Te aviso si llega algo peligroso", "Privados|Grupos"),
        "guide": ("Guía de<br>seguridad", "Que no te roben la cuenta", "Reglas sencillas"),
        "history": ("Tu<br>historial", "Todo lo que hemos revisado juntos", "Estadísticas"),
        "premium": ("Link Guard<br>Premium", "Protección completa sin límites", "Sin límites|Chats 24/7|Informes"),
        "lang": ("Elige tu<br>idioma", "Choose your language", "RU|EN|UA|ES"),
        "safe": ("Todo<br>en orden", "No hay amenazas evidentes", "Sigue atento"),
        "warning": ("Ten<br>cuidado", "Hay señales sospechosas", "Comprueba quién lo envía"),
        "danger": ("¡Peligro!", "No lo abras ni escribas tus datos", "No hagas clic"),
    },
}

FONTS = ('<link href="https://fonts.googleapis.com/css2?family=Unbounded:wght@700;800'
         '&family=Manrope:wght@500;700&display=swap" rel="stylesheet">')


def banner_html(lang, name):
    color, mood, kind = SCREENS[name]
    title, sub, chips = COPY[lang][name]
    a = ACCENT[color]
    chips = "".join(f"<span>{c}</span>" for c in chips.split("|"))
    stars = "".join(
        f'<i style="left:{(i * 397) % 1270}px;top:{(i * 233 + 41) % 710}px;width:{2 + i % 4}px;'
        f'height:{2 + i % 4}px;opacity:{.12 + (i % 5) / 12}"></i>' for i in range(70))
    return f"""<!doctype html><meta charset="utf-8">{FONTS}<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:1280px;height:720px;overflow:hidden;color:#fff;font-family:Manrope,sans-serif;
background:radial-gradient(800px 700px at 80% 45%,{a}66,transparent 65%),
radial-gradient(700px 500px at 0% 100%,#5b4bdb55,transparent 70%),linear-gradient(135deg,#0a0f24,#131a3a)}}
body:before{{content:"";position:absolute;inset:0;background-image:linear-gradient(#ffffff0c 1px,transparent 1px),
linear-gradient(90deg,#ffffff0c 1px,transparent 1px);background-size:64px 64px;
-webkit-mask-image:linear-gradient(115deg,transparent 15%,#000)}}
i{{position:absolute;border-radius:9px;background:#fff}}
.orb{{position:absolute;border-radius:50%;left:980px;top:360px;transform:translate(-50%,-50%);border:2px solid {a}44}}
svg{{position:absolute;width:520px;left:720px;top:80px}}
.text{{position:absolute;left:72px;top:0;height:720px;width:660px;display:flex;flex-direction:column;
justify-content:center;align-items:flex-start;gap:30px}}
.brand{{display:flex;align-items:center;gap:14px;font:800 22px Unbounded,sans-serif;letter-spacing:5px;color:#c9d5ff}}
.brand b{{width:15px;height:15px;border-radius:50%;background:{a};box-shadow:0 0 22px 5px {a}}}
h1{{font:800 58px/1.18 Unbounded,sans-serif;letter-spacing:-1px;text-shadow:0 8px 40px #0008}}
p{{font-size:28px;line-height:1.4;color:#c3cdf0;max-width:580px}}
.chips{{display:flex;gap:12px;flex-wrap:wrap}}
.chips span{{font-weight:700;font-size:21px;padding:11px 22px;border-radius:40px;background:#ffffff14;border:1.5px solid {a}99}}
</style>{stars}<div class="orb" style="width:470px;height:470px;background:{a}1c"></div>
<div class="orb" style="width:600px;height:600px"></div>{mascot(mood, kind, color, .2)}
<div class="text"><div class="brand"><b></b>LINK GUARD</div><h1>{title}</h1><p>{sub}</p><div class="chips">{chips}</div></div>"""


def sticker_webm(page, name, spec, fps=30, seconds=2):
    color, mood, kind = spec
    page.set_viewport_size({"width": 512, "height": 512})
    page.set_content('<style>body{margin:0;background:transparent}svg{display:block;width:488px;'
                     'height:512px;margin-left:12px}</style><div id="s"></div>')
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(fps * seconds):
            page.evaluate("s => document.getElementById('s').innerHTML = s",
                          mascot(mood, kind, color, i / (fps * seconds)))
            page.screenshot(path=f"{tmp}/{i:03}.png", omit_background=True)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
                        "-framerate", str(fps), "-i", f"{tmp}/%03d.png", "-c:v", "libvpx-vp9",
                        "-pix_fmt", "yuva420p", "-b:v", "500k", "-crf", "36", "-auto-alt-ref", "0",
                        "-an", str(OUT / "stickers" / f"{name}.webm")], check=True)


def main():
    (OUT / "stickers").mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_viewport_size({"width": 1280, "height": 720})
        for lang in COPY:
            (OUT / lang).mkdir(exist_ok=True)
            for name in SCREENS:
                page.set_content(banner_html(lang, name), wait_until="networkidle")
                page.evaluate("document.fonts.ready")
                page.screenshot(path=str(OUT / lang / f"{name}.jpg"), type="jpeg", quality=87)
        page.set_viewport_size({"width": 1024, "height": 1024})
        page.set_content(f"""<style>body{{margin:0;width:1024px;height:1024px;overflow:hidden;
background:radial-gradient(circle at 50% 42%,#7cc4ff,#4f6bff 45%,#2a1a72 100%)}}
.r{{position:absolute;border-radius:50%;border:4px solid #ffffff2e;left:50%;top:50%;transform:translate(-50%,-50%)}}
svg{{position:absolute;width:1080px;left:-28px;top:40px}}</style>
<div class="r" style="width:760px;height:760px"></div><div class="r" style="width:920px;height:920px"></div>
{mascot("wink", "", "cyan")}""")
        page.screenshot(path=str(OUT / "avatar.jpg"), type="jpeg", quality=93)
        for name, spec in STICKERS.items():
            sticker_webm(page, name, spec)
        browser.close()


if __name__ == "__main__":
    main()
