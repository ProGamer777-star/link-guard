"""Local QR decoding and multilingual, heuristic social-engineering indicators."""
import io
import re
import unicodedata

import zxingcpp
from PIL import Image

# Decode images locally with explicit limits; never visit any decoded address here.
MAX_QR_PIXELS = 16_000_000
MAX_QR_TEXT = 4096
MAX_TEXT = 16_384
Image.MAX_IMAGE_PIXELS = MAX_QR_PIXELS


def read_qr(data: bytes) -> list:
    """Return bounded decoded text, not an assurance that any QR is safe."""
    try:
        with Image.open(io.BytesIO(data)) as original:
            if not (0 < original.width * original.height <= MAX_QR_PIXELS):
                return []
            image = original.convert("RGB")
        return [code.text for code in zxingcpp.read_barcodes(image) if code.text and len(code.text) <= MAX_QR_TEXT][:8]
    except Exception:
        return []


def _near(a: str, b: str, gap: int = 70) -> str:
    """Two indicators must occur close together in the same sentence."""
    return rf"(?:{a})[^.!?;\n]{{0,{gap}}}(?:{b})|(?:{b})[^.!?;\n]{{0,{gap}}}(?:{a})"


_ASK = (r"\b(?:скинь(?:те)?|пришли(?:те)?|отправь(?:те)?|сообщи(?:те)?|продиктуй(?:те)?|назови(?:те)?|"
        r"надішли(?:ть|те)?|відправ(?:те)?|назви(?:те)?|send|share|tell|provide|forward|env[ií]a|mande|manda|p[áa]same|dime)\b")
_CODE = (r"(?:\b(?:код|code|c[óo]digo)\b[^.!?;\n]{0,30}(?:смс|sms|телеграм|telegram|подтвержд|підтвердж|verif|confirm)|"
         r"(?:смс|sms|verification|confirmation)[- ]?(?:код|code|c[óo]digo)|\b(?:OTP|2FA)\b|одноразов\w+ код|c[óo]digo de verificaci[oó]n)")
_CREDENTIAL = (r"\b(?:парол\w*|пароль|passwords?|contrase[ñn]a|seed\s+phrase|recovery\s+phrase|mnemonic\s+phrase|"
               r"сид[- ]фраз\w*|мнемоническ\w+ фраз\w*|фраз\w+ восстановлен\w*|фраз\w+ відновлен\w*|frase de recuperaci[oó]n)\b")
_PAYMENT = (r"(?:оплат\w*|плат[её]ж|перевод\w*|комисси\w*|комісі\w*|сплат\w*|переказ\w*|fee|payment|pay\b|deposit|comisi[oó]n|paga\w*|dep[oó]sito)")
_REWARD = (r"(?:получ\w+ (?:приз|выигрыш|деньг|выплат)|забрат\w* (?:приз|выигрыш)|разблокир\w* (?:деньг|средств|вывод)|"
           r"отрим\w+ (?:приз|виграш|грош|виплат)|розблок\w+ (?:грош|кошт)|claim (?:your )?(?:prize|reward|winnings)|"
           r"unlock (?:your )?(?:funds|withdrawal|payment)|release (?:your )?funds|recibir (?:el |tu )?(?:premio|dinero)|desbloquear (?:fondos|retiro))")
_URGENCY = (r"(?:срочно|немедленно|прямо сейчас|в течение \d+\s*(?:мин|час)|последн\w+ шанс|терміново|негайно|"
            r"протягом \d+\s*(?:хвил|годин)|urgent(?:ly)?|immediately|right now|within \d+\s*(?:min|hour)|last chance|"
            r"urgente|inmediatamente|ahora mismo|en \d+\s*(?:minuto|hora))")
_THREAT = (r"(?:(?:аккаунт|уч[её]тн\w+ запис|рахунок|обліков\w+ запис|account|cuenta)[^.!?;\n]{0,35}"
           r"(?:заблок\w*|удал\w*|видал\w*|закро\w*|приостанов\w*|suspend\w*|block\w*|delet\w*|clos\w*|bloque\w*|elimin\w*|cerrad\w*)|"
           r"(?:заблок\w*|удал\w*|видал\w*|suspend\w*|block\w*|delet\w*|bloque\w*|elimin\w*)[^.!?;\n]{0,25}(?:аккаунт|account|cuenta))")
_REMOTE_ASK = (r"\b(?:установи(?:те)?|скачай(?:те)?|запусти(?:те)?|покажи(?:те)?|включи(?:те)?|встанови(?:ть|те)?|"
               r"завантаж(?:те)?|увімкни(?:ть|те)?|install|download|enable|share|show|instala|descarga|activa|comparte)\b")
_REMOTE = (r"(?:удал[её]нн\w+ доступ|демонстрац\w+ экран\w*|віддален\w+ доступ|показ\w+ екран\w*|remote access|"
           r"screen shar(?:e|ing)|(?:your |tu )?screen|anydesk|teamviewer|rustdesk|acceso remoto|compartir pantalla)")

SCAM_PATTERNS = {
    "code_request": _near(_ASK, _CODE),
    "credential_request": _near(_ASK, _CREDENTIAL),
    "money": _near(r"займи|одолжи|переведи|позич|перекинь|lend me|send me|pr[ée]stame|transfi[ée]reme",
                   r"денег|деньг|\bруб|гроші|грош|\bгрн|money|\$|€|dinero|плата|\bна карт"),
    "prize": r"вы выиграли|ты выиграл|ви виграли|ти виграв|you(?:['’]ve| have)? won\b|has ganado|ha ganado",
    "fee_prize": _near(_PAYMENT, _REWARD),
    "gift": _near(r"premium|прем[иі]ум", r"бесплатн|в подарок|безкоштовн|у подарунок|\bfree\b|gratis|de regalo", 45),
    "invest": (r"пассивн\w+ доход|пасивн\w+ дох|гарантированн\w+ (?:доход|прибыл)|гарантован\w+ (?:дох|прибут)|"
               r"удво\w+ (?:ваш|свой|депозит)|guaranteed (?:income|profit|returns)|double your (?:money|crypto)|"
               r"ganancias? garantizadas?|duplica tu dinero"),
    "urgency": _near(_URGENCY, _THREAT),
    "remote_access": _near(_REMOTE_ASK, _REMOTE),
}
_COMPILED = {code: re.compile(pattern, re.IGNORECASE) for code, pattern in SCAM_PATTERNS.items()}
_VOTE = re.compile(r"проголосуй(?:те)?|проголосуйте|голосуй(?:те)?|vote for|vota por|vota a", re.IGNORECASE)
_LINK = re.compile(r"https?://|\bwww\.|\bt\.me/|\b(?:[\w-]+\.)+[a-z]{2,}(?:/|\b)", re.IGNORECASE)
# Suppress straightforward warnings/advice, not general negation across a whole message.
_NEGATIVE_ASK = re.compile(r"(?:\b(?:не|никогда не|ніколи не|never|do not|don['’]t|no|nunca)\s+(?:" + _ASK + r"|" + _REMOTE_ASK + r"))", re.IGNORECASE)
_BIDI_OVERRIDE = frozenset("\u202a\u202b\u202c\u202d\u202e")
_HIDDEN_WORD = re.compile(r"(?<=[A-Za-zА-Яа-яЁёІіЇїЄє0-9])(?:[\u200b\u2060\ufeff]+)(?=[A-Za-zА-Яа-яЁёІіЇїЄє0-9])")


def _visible_normalized(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) != "Cf")


def scam_signs(text: str) -> list:
    """Heuristic warning codes (not proof of fraud); no network or data storage."""
    original = str(text or "")[:MAX_TEXT]
    normalized = _visible_normalized(original)
    found = []
    for code, pattern in _COMPILED.items():
        for match in pattern.finditer(normalized):
            if code in {"code_request", "credential_request", "remote_access"}:
                phrase = normalized[max(0, match.start() - 18):match.end()]
                if _NEGATIVE_ASK.search(phrase):
                    continue
            found.append(code)
            break
    if _VOTE.search(normalized) and _LINK.search(normalized):
        found.append("vote")
    if any(c in _BIDI_OVERRIDE for c in original) or _HIDDEN_WORD.search(original):
        found.append("visibility")
    return found
