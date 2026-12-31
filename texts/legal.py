"""Versioned bot notices; docs/ contains the same text delivered in private chat."""
from functools import lru_cache
from html import escape
import os
from pathlib import Path
import unicodedata

VERSION = "2026-12-31.2"
_DOCS = Path(__file__).resolve().parents[1] / "docs"
_FILES = {"terms": "TERMS.md", "privacy": "PRIVACY.md"}
_LABELS = {
    "ru": ("Редакция", "Оператор", "Контакт", "Поддержка в боте: /paysupport"),
    "en": ("Version", "Operator", "Contact", "Bot support: /paysupport"),
    "uk": ("Редакція", "Оператор", "Контакт", "Підтримка в боті: /paysupport"),
    "es": ("Versión", "Operador", "Contacto", "Soporte del bot: /paysupport"),
}


@lru_cache(maxsize=2)
def _load(kind: str) -> dict[str, tuple[str, ...]]:
    raw = (_DOCS / _FILES[kind]).read_text(encoding="utf-8")
    if not raw.splitlines()[0].endswith(" · " + VERSION):
        raise ValueError(f"{kind}: document version does not match the acceptance gate")
    result = {}
    for section in raw.split("\n## ")[1:]:
        lang, _, body = section.partition("\n")
        if lang not in _LABELS or lang in result:
            raise ValueError(f"{kind}: unexpected language heading {lang!r}")
        items = []
        for page in ("\n" + body).split("\n### ")[1:]:
            title, _, paragraphs = page.partition("\n")
            if not title.strip() or not paragraphs.strip():
                raise ValueError(f"{kind}/{lang}: empty legal page")
            items.append(f"<b>{escape(title.strip())}</b>\n\n{escape(paragraphs.strip())}")
        if not items:
            raise ValueError(f"{kind}/{lang}: no legal pages")
        result[lang] = tuple(items)
    if result.keys() != _LABELS.keys():
        raise ValueError(f"{kind}: incomplete languages")
    return result


def _setting(key: str) -> str:
    value = os.getenv(key, "")
    # Contact information is displayed as plain text, never interpolated into markup or URLs.
    value = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
    return escape(value.strip()[:120], quote=False)


def pages(kind: str, lang: str) -> tuple[str, ...]:
    """Return one HTML-safe Telegram message per page; edits do not mutate the cached source."""
    locale = (lang or "ru").lower().replace("_", "-").split("-")[0]
    locale = locale if locale in _LABELS else "ru"
    version_label, operator_label, contact_label, fallback = _LABELS[locale]
    operator = _setting("LEGAL_OPERATOR_NAME")
    contact = _setting("LEGAL_CONTACT") or _setting("SUPPORT_CONTACT")
    extra = [f"{version_label}: {VERSION}"]
    if operator:
        extra.append(f"{operator_label}: {operator}")
    extra.append(fallback)
    if contact:
        extra.append(f"{contact_label}: {contact}")
    first, *rest = _load(kind)[locale]
    return (first + "\n\n" + "\n".join(extra), *rest)
