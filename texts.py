"""Все тексты бота на двух языках."""

TEXTS = {
    "ru": {
        "captcha": "🤖 Нажмите кнопку с кодом, который на картинке.",
        "wrong": "❌ Неверно",
        "blocked": "⏳ Слишком много ошибок. Попробуйте через минуту: /start",
        "choose_lang": "🌐 <b>Выберите язык</b>\nChoose your language",
        "lang_saved": "Язык: русский",
        "menu": "🛡 <b>Link Guard</b>\n\nПроверяю ссылки и файлы на фишинг и вирусы.\n"
                "Выберите действие или просто пришлите ссылку или файл.",
        "link": "🔗 <b>Проверка ссылки</b>\n\nОтправьте ссылку, начинающуюся с http:// или https://",
        "file": "📎 <b>Проверка файла</b>\n\nОтправьте файл. Файлы до 20 МБ скачиваются "
                "для проверки, архивы внутри не проверяются.",
        "help": "❓ <b>Как это работает</b>\n\n"
                "• Ссылки: домен, его возраст, сертификат, редиректы, содержимое страницы "
                "и базы угроз.\n"
                "• Файлы: расширение и хеш по базе VirusTotal, если она подключена.\n\n"
                "🟢 явных угроз нет\n🟡 будьте осторожны\n🔴 не открывайте\n\n"
                "Зелёный результат не гарантирует безопасность.",
        "btn_link": "🔗 Проверить ссылку",
        "btn_file": "📎 Проверить файл",
        "btn_help": "❓ Помощь",
        "btn_lang": "🌐 Язык",
        "btn_back": "⬅️ Назад",
        "btn_menu": "🏠 Меню",
        "safe": "🟢 Явных угроз не найдено",
        "warning": "🟡 Осторожно",
        "danger": "🔴 Опасно",
        "threat": "Тип угрозы",
        "leads_to": "Ведёт на",
        "check_failed": "Не удалось проверить ссылку.",
        "threats": {},
        "url_flags": {},
        "file_flags": {
            "bad_ext": "Опасное расширение файла",
            "archive": "Архив: содержимое не проверяется",
            "download_fail": "Не удалось скачать файл",
            "too_big": "Файл больше 20 МБ, не скачивался",
            "vt_file": "VirusTotal нашёл угрозы",
            "vt_clean": "VirusTotal: угроз не найдено",
        },
    },
    "en": {
        "captcha": "🤖 Tap the button with the code shown in the picture.",
        "wrong": "❌ Wrong",
        "blocked": "⏳ Too many mistakes. Try again in a minute: /start",
        "choose_lang": "🌐 <b>Choose your language</b>\nВыберите язык",
        "lang_saved": "Language: English",
        "menu": "🛡 <b>Link Guard</b>\n\nI check links and files for phishing and malware.\n"
                "Pick an action or just send a link or a file.",
        "link": "🔗 <b>Link check</b>\n\nSend a link starting with http:// or https://",
        "file": "📎 <b>File check</b>\n\nSend a file. Files up to 20 MB are downloaded "
                "for the check; archive contents are not inspected.",
        "help": "❓ <b>How it works</b>\n\n"
                "• Links: domain, its age, certificate, redirects, page content "
                "and threat databases.\n"
                "• Files: extension, and the hash against VirusTotal when connected.\n\n"
                "🟢 no obvious threats\n🟡 be careful\n🔴 do not open\n\n"
                "A green result does not guarantee safety.",
        "btn_link": "🔗 Check a link",
        "btn_file": "📎 Check a file",
        "btn_help": "❓ Help",
        "btn_lang": "🌐 Language",
        "btn_back": "⬅️ Back",
        "btn_menu": "🏠 Menu",
        "safe": "🟢 No obvious threats",
        "warning": "🟡 Caution",
        "danger": "🔴 Dangerous",
        "threat": "Threat type",
        "leads_to": "Leads to",
        "check_failed": "Could not check the link.",
        "threats": {
            "кража Telegram-аккаунта": "Telegram account theft",
            "фишинг / вредоносная ссылка": "phishing / malicious link",
            "подозрительная ссылка": "suspicious link",
        },
        "url_flags": {
            "official": "Official domain",
            "punycode": "Punycode in the domain",
            "mixed_script": "Mixed alphabets in the domain",
            "brand": "Brand imitation",
            "tld": "Suspicious TLD: .{suffix}",
            "ip": "Link to an IP address",
            "subdomain": "Deep subdomain",
            "fresh_domain": "Domain registered {age} days ago",
            "young_domain": "Young domain ({age} days)",
            "ssl": "SSL certificate problems",
            "form_password": "Password form",
            "form_code": "Asks for a code",
            "qr": "QR code on the page",
            "mentions_telegram": "Mentions Telegram/Fragment",
            "redirect_cross": "Redirects to another domain: {domain}",
            "tme_invite": "Telegram invite link",
            "tme_user": "Link to a user or channel",
            "urlhaus": "URLhaus: listed as malicious",
            "urlscan": "urlscan.io: {n} malicious scans",
            "gsb": "Google Safe Browsing: threat",
            "vt": "VirusTotal: {n} detections",
        },
        "file_flags": {
            "bad_ext": "Dangerous file extension",
            "archive": "Archive: contents are not checked",
            "download_fail": "Could not download the file",
            "too_big": "File is over 20 MB, not downloaded",
            "vt_file": "VirusTotal found threats",
            "vt_clean": "VirusTotal: no threats found",
        },
    },
}
