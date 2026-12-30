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
        "btn_connect": "🔌 Подключить к моим чатам",
        "btn_group": "➕ Добавить в группу",
        "btn_mode_chat": "🔔 Предупреждать: прямо в чате",
        "btn_mode_me": "🔕 Предупреждать: только меня",
        "connect": "🔌 <b>Защита ваших чатов</b>\n\n"
                   "<b>Личные чаты</b>\n1. Настройки Telegram → Chat Automation "
                   "(Автоматизация чатов)\n2. Добавьте @{bot} и выберите чаты\n"
                   "3. Чтобы я писал в чат, разрешите отвечать на сообщения\n\n"
                   "<b>Группы</b>\nНажмите «Добавить в группу».\n\n"
                   "Я пишу только о подозрительном. «Прямо в чате» — сообщение уйдёт "
                   "от вашего имени, собеседник его увидит. Переключить можно кнопкой ниже.",
        "connected": "✅ Бот подключён к вашим чатам. Напишу, если пришлют что-то подозрительное. "
                     "Где предупреждать, настраивается в меню «Подключить к моим чатам».",
        "disconnected": "Бот отключён от ваших чатов.",
        "from_chat": "⚠️ Сообщение из чата с <b>{name}</b>",
        "why": {
            "punycode": "Адрес содержит спецсимволы, которыми подделывают известные сайты.",
            "mixed_script": "Русские буквы смешаны с латинскими, чтобы адрес выглядел как настоящий.",
            "brand": "В адресе название известного сервиса, но это не его официальный сайт.",
            "tld": "Такие доменные зоны дешёвые, их часто берут мошенники.",
            "ip": "Вместо названия сайта голые цифры, обычные сервисы так не делают.",
            "subdomain": "Длинный адрес может прятать настоящий домен.",
            "fresh_domain": "Фишинговые сайты обычно живут несколько дней.",
            "young_domain": "Сайт появился недавно и ещё не заслужил доверия.",
            "ssl": "Соединению с сайтом нельзя доверять.",
            "form_password": "Сомнительный сайт просит пароль: его могут украсть.",
            "form_code": "Сомнительный сайт просит код: так угоняют аккаунты.",
            "qr": "Сканирование QR может дать доступ к вашему аккаунту.",
            "mentions_telegram": "Посторонний сайт прикрывается именем Telegram.",
            "redirect_cross": "Ссылка ведёт не туда, куда выглядит.",
            "urlhaus": "Адрес есть в базе вредоносных ссылок.",
            "urlscan": "Другие проверки уже находили здесь угрозы.",
            "gsb": "Google считает этот адрес опасным.",
            "vt": "Антивирусы считают этот адрес опасным.",
            "bad_ext": "Такой файл запускает программу и может заразить устройство.",
            "archive": "Внутри архива может быть что угодно, я его не открываю.",
            "vt_file": "Антивирусы распознали вредоносный код.",
        },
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
        "btn_connect": "🔌 Connect to my chats",
        "btn_group": "➕ Add to a group",
        "btn_mode_chat": "🔔 Warn: right in the chat",
        "btn_mode_me": "🔕 Warn: only me",
        "connect": "🔌 <b>Protect your chats</b>\n\n"
                   "<b>Private chats</b>\n1. Telegram Settings → Chat Automation\n"
                   "2. Add @{bot} and pick the chats\n"
                   "3. To let me write in the chat, allow replying to messages\n\n"
                   "<b>Groups</b>\nTap “Add to a group”.\n\n"
                   "I only speak up about suspicious things. “Right in the chat” sends the "
                   "warning in your name, so the other person sees it. Switch it below.",
        "connected": "✅ The bot is connected to your chats. I will warn about suspicious content. "
                     "Choose where in “Connect to my chats”.",
        "disconnected": "The bot was disconnected from your chats.",
        "from_chat": "⚠️ A message in the chat with <b>{name}</b>",
        "why": {
            "punycode": "The address uses special characters that imitate well-known sites.",
            "mixed_script": "Cyrillic and Latin letters are mixed to mimic a real address.",
            "brand": "The address names a known service but is not its official site.",
            "tld": "These domain zones are cheap and popular with scammers.",
            "ip": "Bare numbers instead of a site name, which normal services avoid.",
            "subdomain": "A long address can hide the real domain.",
            "fresh_domain": "Phishing sites usually live only a few days.",
            "young_domain": "The site is new and has no reputation yet.",
            "ssl": "The connection to this site cannot be trusted.",
            "form_password": "A doubtful site asks for a password, which can be stolen.",
            "form_code": "A doubtful site asks for a code, which is how accounts get hijacked.",
            "qr": "Scanning the QR code may give access to your account.",
            "mentions_telegram": "An unrelated site hides behind the Telegram name.",
            "redirect_cross": "The link does not lead where it appears to.",
            "urlhaus": "The address is in a malicious link database.",
            "urlscan": "Earlier scans already found threats here.",
            "gsb": "Google considers this address dangerous.",
            "vt": "Antivirus engines consider this address dangerous.",
            "bad_ext": "This kind of file runs a program and can infect your device.",
            "archive": "An archive can contain anything, and I do not open it.",
            "vt_file": "Antivirus engines detected malicious code.",
        },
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
