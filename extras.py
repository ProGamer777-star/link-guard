"""QR-коды и признаки мошенничества в тексте."""
import io
import re

import zxingcpp
from PIL import Image

Image.MAX_IMAGE_PIXELS = 40_000_000


def read_qr(data: bytes) -> list:
    """Содержимое всех QR-кодов на картинке."""
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
        return [code.text for code in zxingcpp.read_barcodes(image) if code.text]
    except Exception:
        return []


def _near(a: str, b: str, gap: int = 60) -> str:
    """a и b рядом в любом порядке."""
    return rf"(?:{a})[^.!?\n]{{0,{gap}}}(?:{b})|(?:{b})[^.!?\n]{{0,{gap}}}(?:{a})"


_ASK = (r"скинь|пришли|отправь|сообщи|продиктуй|назови|надішли|скинь|відправ|назви|"
        r"\bsend\b|\bshare\b|\btell\b|env[ií]a|manda|p[áa]same|dime")

SCAM_PATTERNS = {
    # просят код из SMS или Telegram
    "code_request": _near(_ASK, r"(?:\bкод\b|\bcode\b|c[óo]digo)[^.!?\n]{0,30}"
                                r"(?:смс|sms|телеграм|telegram|подтвержд|підтвердж|verif|confirm)|"
                                r"(?:смс|sms)[- ]?(?:код|code|c[óo]digo)"),
    "money": _near(r"займи|одолжи|переведи|позич|перекинь|lend me|send me|préstame|pr[ée]stame|transfi[ée]reme",
                   r"денег|деньг|\bруб|гроші|грош|\bгрн|money|\$|€|dinero|плата|\bна карт"),
    "prize": r"вы выиграли|ты выиграл|ви виграли|ти виграв|you(?:'ve| have)? won\b|has ganado|ha ganado",
    "gift": _near(r"premium|прем[иі]ум", r"бесплатн|в подарок|безкоштовн|у подарунок|\bfree\b|gratis|de regalo", 40),
    "invest": (r"пассивн\w+ доход|пасивн\w+ дох|гарантированн\w+ (?:доход|прибыл)|гарантован\w+ (?:дох|прибут)|"
               r"удво\w+ (?:ваш|свой|депозит)|guaranteed (?:income|profit|returns)|double your (?:money|crypto)|"
               r"ganancias? garantizadas?|duplica tu dinero"),
}
_COMPILED = {code: re.compile(p, re.IGNORECASE) for code, p in SCAM_PATTERNS.items()}
_VOTE = re.compile(r"проголосуй|проголосуйте|проголосуйте|vote for|vota por|vota a", re.IGNORECASE)


def scam_signs(text: str) -> list:
    """Коды признаков мошенничества, найденных в сообщении."""
    text = text or ""
    found = [code for code, pattern in _COMPILED.items() if pattern.search(text)]
    if _VOTE.search(text) and "http" in text.lower():
        found.append("vote")
    return found
