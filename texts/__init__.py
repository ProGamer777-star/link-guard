"""Тексты бота. Чтобы добавить язык, скопируйте en.py и переведите."""
from . import en, es, ru, uk

TEXTS = {"ru": ru.T, "en": en.T, "uk": uk.T, "es": es.T}

# Тест «найди фишинг»: два адреса и номер настоящего (0 или 1).
# Пояснения лежат в T["quiz_why"] в том же порядке.
QUIZ = [
    (("telegram.org", "telegram-premium.gift"), 0),
    (("steamcommunlty.com", "steamcommunity.com"), 1),
    (("paypal.com.secure-login.top", "paypal.com"), 1),
    (("apple.com", "аpple.com"), 0),
    (("google.com@198.51.100.7", "accounts.google.com"), 1),
    (("github.com", "github-security.xyz"), 0),
]
