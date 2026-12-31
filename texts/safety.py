"""Localized AntiScam Safety Center and account navigation."""

COPY = {
    "ru": {
        "btn_checks": "Проверить",
        "btn_protection": "Защита",
        "btn_account": "Мой аккаунт",
        "btn_helpdesk": "Помощь",
        "btn_my_data": "История и данные",
        "btn_how": "Как пользоваться",
        "btn_payment_terms": "Условия оплаты",
        "btn_agreement": "Пользовательское соглашение",
        "btn_policy": "Политика конфиденциальности",
        "checks": "<b>Проверить</b>\n\nЧто хотите проверить? Ссылку, файл или фото QR-кода можно отправить прямо в чат. Для проверки сообщения выберите «Проверить текст».",
        "protection": "<b>Защита</b>\n\nПодключите бота к чату, проверьте себя на примерах фишинга или откройте план действий, если уже что-то случилось.",
        "account_hub": "<b>Мой аккаунт</b>\n\nЗдесь собраны подписка, приглашения друзей, история проверок и отзывы о Premium.",
        "helpdesk": "<b>Помощь</b>\n\nКак работает проверка, куда написать и кто делает AntiScam.",
        "settings": "<b>Настройки AntiScam</b>\n\nВыберите язык, настройте новости или откройте документы бота.",
        "btn_safety": "Центр безопасности",
        "btn_settings": "Настройки",
        "btn_scam": "Проверить текст",
        "btn_privacy": "Конфиденциальность",
        "btn_invite": "Пригласить друзей",
        "btn_done": "Готово",
        "btn_reset": "Сбросить отметки",
        "btn_erase": "Удалить историю",
        "btn_erase_yes": "Удалить историю",
        "btn_erase_no": "Нет, оставить",
        "btn_repeat": "Новый текст",
        "btn_report_key": "Отчёт о файле",
        "btn_evidence_guide": "Доказательства",
        "evidence_guide": "<b>Как сохранить доказательства</b>\n\nНе рискуйте ради снимка экрана: при угрозе деньгам сначала свяжитесь с банком, при подозрении на заражение используйте другое доверенное устройство.\n\n<b>1. Сохраните оригиналы.</b> Не удаляйте переписку и квитанции. Сохраните снимки с датой и именем отправителя, не открывая подозрительный файл или ссылку повторно.\n\n<b>2. Запишите факты.</b> В личной заметке отметьте время, что произошло, сумму и номер операции, если были.\n\n<b>3. Защитите данные.</b> Храните оригиналы в закрытом месте. Перед передачей копии скройте пароли, коды, полные реквизиты карты и лишние личные данные.\n\n<b>4. Сообщите официально.</b> Используйте приложение банка, официальный канал поддержки сервиса или штатную кнопку жалобы. Передавайте только необходимые сведения.\n\nНе вступайте в спор и не платите за «возврат» денег. Загружать материалы в AntiScam не нужно.",
        "btn_result_key": "Ссылки, QR, текст",
        "result_key": "<b>Как читать результат проверки</b>\n\n<b>Ссылка.</b> Анализируем структуру адреса и доступную репутацию домена. Сам сайт не посещается: содержимое и перенаправления неизвестны.\n\n<b>QR-код.</b> Бот распознаёт код и, если находит веб-адрес, проверяет его как ссылку. Неизвестный или непрочитанный код нельзя считать безопасным.\n\n<b>Текст.</b> Ищем типичные признаки: просьбы о кодах, паролях или срочном переводе. Это не доказывает обман и не проверяет личность отправителя.\n\n<b>Совпадение с базой угроз.</b> Не открывайте ссылку. Эвристическое предупреждение (например, похожее написание адреса) тоже требует осторожности, но может ошибаться.\n\n<b>Нет совпадений.</b> В доступных источниках или шаблонах сигнал не найден; это не гарантия безопасности.\n\n<b>Нет данных / проверка неполна.</b> Сведений недостаточно для вывода. Проверяйте просьбы по известному контакту или через официальное приложение.",
        "report_key": "<b>Как читать отчёт о файле</b>\n\n<b>Признаков не найдено.</b> В проверенной части не обнаружено известных признаков. Это не гарантия безопасности.\n\n<b>Проверено не всё.</b> Например, часть архива защищена паролем или достигнут лимит. О непрочитанном содержимом бот ничего не знает.\n\n<b>Найдены признаки угрозы.</b> Отложите открытие и прочитайте причины в отчёте. Уточните у отправителя другим способом, что именно он прислал.\n\n<b>Только SHA-256.</b> Это отпечаток файла. По нему можно узнать имеющуюся репутацию, но не содержимое архива. Отсутствие сведений не означает, что файл безопасен.\n\n<b>Состав ZIP в Mini App.</b> Читается только оглавление на устройстве, без отправки, распаковки или списания проверки. Число исполняемых файлов и архивов — по расширениям; заявленные размеры не подтверждены. Предпросмотр может быть недоступен. Это не SHA-256 и не подробная проверка содержимого на сервере.",
        "steps_done": "Вы отметили все шаги. Это ваш список действий, не подтверждение безопасности. Чтобы снова увидеть подсказку, снимите отметку с нужного шага.",
        "safety": "<b>Что произошло?</b>\n\nВыберите действие, похожее на вашу ситуацию. Не нужно отправлять боту переписку, пароли, коды или реквизиты.\n\nЕсли случаев несколько, пользуйтесь доверенным устройством. При угрозе деньгам свяжитесь с банком сразу.\n\nОтметки чек-листа остаются в текущем сообщении, а не в профиле AntiScam.",
        "btn_telegram_checkup": "Проверка настроек Telegram",
        "telegram_checkup": {
            "title": "Проверка настроек Telegram",
            "intro": "Пройдите эти 6 пунктов самостоятельно. Бот не читает и не проверяет настройки Telegram; ваши отметки остаются в текущем сообщении.",
            "done": "Вы отметили все пункты. Это не гарантия защиты: повторите чек-лист после смены телефона или настроек.",
            "steps": [
                [
                    "Двухэтапная защита",
                    "В настройках безопасности включите двухэтапную проверку (облачный пароль). Проверьте почту восстановления."
                ],
                [
                    "Активные сеансы",
                    "В настройках откройте «Устройства» или «Активные сеансы». Завершите неизвестные, сохранив свой доступ."
                ],
                [
                    "Номер и контакты",
                    "В разделе конфиденциальности проверьте видимость номера, поиск по номеру и синхронизацию контактов."
                ],
                [
                    "Коды и запросы входа",
                    "Не передавайте никому коды и пароль; не подтверждайте неожиданные запросы на вход."
                ],
                [
                    "Автозагрузка файлов",
                    "В настройках данных и памяти проверьте автозагрузку. Не запускайте неожиданные вложения."
                ],
                [
                    "Деньги и доверенные контакты",
                    "Перед переводом подтвердите просьбу через известный вам номер или другой независимый канал."
                ]
            ]
        },
        "web_triage_body": "Выберите действие, похожее на вашу ситуацию. Не нужно отправлять боту переписку, пароли, коды или реквизиты.\n\nЕсли случаев несколько, пользуйтесь доверенным устройством. При угрозе деньгам свяжитесь с банком сразу.\n\nОтмечайте выполненное самостоятельно. Эти отметки не сохраняются в профиле.",
        "web_checkup_intro": "Пройдите эти 6 пунктов самостоятельно. AntiScam не читает и не проверяет настройки Telegram; ваши отметки не сохраняются в профиле.",
        "triage_labels": {
            "link": "Перешли по ссылке / QR",
            "account": "Пароль, код или чужой вход",
            "payment": "Оплата или данные карты",
            "device": "Запуск файла / приложения",
            "unsure": "Не уверен, что произошло"
        },
        "triage_now": "Что сделать прямо сейчас",
        "triage_followup": "Затем пройдите подходящие шаги",
        "triage_unsure": "<b>Не знаете, какой план выбрать?</b>\n\nПока неясно, что произошло, прекратите подозрительное общение и не соглашайтесь на новые действия. Откройте нужный сервис самостоятельно.\n\n<b>Деньги или карта?</b> Есть перевод, списание или раскрыты реквизиты? Сразу свяжитесь с банком.\n\n<b>Файл или приложение?</b> Если запускали подозрительный файл или установили подозрительное приложение, отключите сеть на этом устройстве.\n\n<b>Чужой вход?</b> Ввели пароль, передали код, подтвердили чужой вход или заметили незнакомое устройство? Защитите аккаунт с доверенного устройства.\n\n<b>Только ссылка?</b> Закройте страницу, не возвращайтесь через неё, отмените выданные ей разрешения.\n\nВыберите подходящий план. Если случаев несколько, после одного вернитесь к выбору.",
        "scam": "<b>Проверка сообщения</b>\n\nВ течение 5 минут отправьте следующим сообщением подозрительный текст. До отправки удалите личные данные, коды, пароли, номера карт и ссылки с приватными параметрами.\n\nПроверка ищет характерные признаки мошенничества только в тексте. Ссылки не открываются, текст не записывается в историю; проверка учитывается в дневном лимите.",
        "scam_wait": "Нужен обычный текст без вложений. Удалите личные данные и секреты перед отправкой.",
        "scam_found": "<b>Подозрительные признаки в сообщении</b>",
        "scam_none": "<b>Явные признаки не найдены</b>\n\nПо известным шаблонам не обнаружено совпадений.",
        "scam_caution": "Это не доказательство безопасности или мошенничества. Не сообщайте пароли и коды и уточняйте просьбы о деньгах по независимому каналу.",
        "scam_unknown": "Обнаружен дополнительный подозрительный признак.",
        "btn_data_flow": "Что передаётся при проверке",
        "data_flow": "<b>Данные личных проверок</b>\n\nАккаунт связан с вашим Telegram ID; проверка не анонимна.\n\n<b>Ссылка и QR.</b> Сервер получает присланный адрес или изображение. При запросе репутации внешние базы получают только публичный регистрируемый домен или корневой адрес, без поддомена, пути, параметров и Telegram ID.\n\n<b>Текст.</b> Отдельная проверка обрабатывает текст на сервере, не отправляет его базам угроз и не сохраняет в истории.\n\n<b>Файл.</b> При подробной проверке сервер временно читает байты без запуска. В режиме SHA-256 Mini App вычисляет отпечаток локально и передаёт его, имя, размер, тип и при необходимости связь с отчётом из чата. При включённом VirusTotal туда уходит только SHA-256 исходного файла. Состав ZIP читается на устройстве и не отправляется.\n\nИстория содержит краткую цель, результат и время. Очистка истории не удаляет исходные сообщения в Telegram. Не отправляйте секреты.",
        "privacy": "<b>История и данные</b>\n\nДо 100 сохранённых записей: сокращённая цель (домен или имя файла), результат и время UTC. Для новых проверок сохраняется известный тип (ссылка, файл или QR); неизвестный тип не угадывается. Текст сообщений в историю не попадает.\n\nВ личном чате доступны JSON, TXT-журнал с адресами в неактивном виде и TXT-сводка только по числам. Неоднозначные старые цели скрываются. «Моя активность» и агрегированный отчёт за 7/30 календарных дней UTC учитывают лишь сохранённые записи. TXT-журнал и сводки доступны также в Mini App.\n\nИсторию можно удалить отдельно. Подписка, платежи и сообщения в Telegram при этом сохранятся.",
        "erase_prompt": "<b>Удалить историю проверок?</b>\n\nБудут удалены записи проверок из базы AntiScam только вашего аккаунта. Подписка, платежи, настройки и дневной лимит не изменятся. Сообщения в Telegram также останутся.\n\nДействие нельзя отменить. Подтвердите удаление ниже (кнопка действует 5 минут).",
        "erase_done": "История проверок удалена. Остальные данные не изменены.",
        "erase_cancel": "Удаление отменено. История сохранена.",
        "stale": "Эта кнопка устарела. Откройте нужный экран заново.",
        "private_only": "Действие доступно только в вашем личном чате с ботом.",
        "progress": "Ваши отметки: <b>{count} из {total}</b>",
        "status_free": "Тариф: <b>Бесплатный</b>\nСегодня осталось {remaining} из {limit} проверок · сброс 00:00 UTC",
        "status_paid": "Тариф: <b>Premium</b> до {date} UTC\nПроверки без дневного лимита",
        "status_unlimited": "Доступ: <b>Без дневного лимита</b>",
        "ref_progress": "Приглашения: {progress}/{goal} до месяца Premium",
        "topics": {
            "link": {
                "title": "Переход по ссылке или QR-коду",
                "intro": "Закройте страницу. Не вводите новые данные и не подтверждайте запросы. Сам переход не доказывает взлом.",
                "steps": [
                    [
                        "Закрыть страницу",
                        "Не открывайте сервис через эту ссылку: используйте его известное приложение или адрес. Если уже разрешили уведомления, отзовите разрешение в браузере."
                    ],
                    [
                        "Если ввели пароль или код",
                        "На доверенном устройстве проверьте сеансы нужного аккаунта. Смените раскрытый пароль в официальном приложении; если использовали его ещё где-то, замените и там."
                    ],
                    [
                        "Если передали данные карты",
                        "Не ждите списания. Свяжитесь с банком через его приложение или по номеру на карте и сообщите, какие данные раскрыли."
                    ],
                    [
                        "Если скачали файл",
                        "Не открывайте его. Если уже запускали файл или установили приложение, перейдите к плану для устройства в Центре безопасности."
                    ]
                ]
            },
            "account": {
                "title": "Пароль, код или неизвестный сеанс",
                "intro": "На доверенном устройстве откройте официальный сервис. Если доступ сохранился, завершите неизвестные сеансы; если нет — начните официальное восстановление.",
                "steps": [
                    [
                        "Проверить сеансы",
                        "В Telegram — Настройки → Устройства. В других сервисах — раздел безопасности аккаунта. Сохраните собственный доступ."
                    ],
                    [
                        "Защитить вход",
                        "Смените раскрытые пароли, в том числе там, где их повторяли. Включите двухэтапную защиту; проверьте почту и способы восстановления."
                    ],
                    [
                        "Восстановить доступ",
                        "Используйте способы восстановления самого сервиса. Не передавайте коды тому, кто предлагает вернуть доступ за деньги."
                    ],
                    [
                        "Предупредить контакты",
                        "Свяжитесь с близкими другим способом: попросите не следовать ссылкам и не переводить деньги."
                    ]
                ]
            },
            "payment": {
                "title": "Подозрительный платёж",
                "intro": "Прямо сейчас свяжитесь с банком или платёжным сервисом по известному номеру либо в официальном приложении. Не ждите нового списания или результата проверки.",
                "steps": [
                    [
                        "Остановить оплату",
                        "Не переводите дополнительные деньги и не переходите по новым ссылкам, даже если обещают возврат."
                    ],
                    [
                        "Связаться с банком",
                        "Сообщите о переводе или раскрытии реквизитов. Уточните, возможны ли остановка платежа и оспаривание; возврат не гарантирован."
                    ],
                    [
                        "Защитить карту",
                        "Если данные карты раскрыты, воспользуйтесь официальной блокировкой/заморозкой и следуйте инструкциям банка."
                    ],
                    [
                        "Сохранить доказательства",
                        "Сохраните квитанции, даты и сообщения локально. Не удаляйте переписку; передавайте документы только через официальные каналы."
                    ]
                ]
            },
            "device": {
                "title": "Возможное заражение устройства",
                "intro": "Если запускали подозрительный файл или установили подозрительное приложение, отключите сеть на этом устройстве. Деньги и доступы защищайте с другого доверенного устройства.",
                "steps": [
                    [
                        "Ограничить связь",
                        "Не вводите больше пароли или коды на подозрительном устройстве. Не давайте никому удалённый доступ."
                    ],
                    [
                        "Защитить аккаунты",
                        "На другом доверенном устройстве смените важные пароли и завершите неизвестные сеансы. Начните с почты и аккаунтов, связанных с оплатой."
                    ],
                    [
                        "Проверить устройство",
                        "Для личного устройства воспользуйтесь штатной защитой или помощью специалиста. Для рабочего или учебного — обратитесь в свою службу IT."
                    ],
                    [
                        "Проверить доступы",
                        "Пересмотрите приложения и разрешения после проверки; не переносите подозрительные файлы на другое устройство."
                    ]
                ]
            }
        },
        "btn_news": "Новости / уведомления",
        "btn_support": "Поддержка",
        "btn_reviews": "Отзывы о Premium",
        "btn_history_export": "Скачать JSON",
        "export_verify": "Сначала подтвердите аккаунт через /start.",
        "export_caption": "<b>История проверок (JSON)</b>\nЗаписей: {count} · скрытых имён: {redacted}.\nДаты указаны в UTC. Неоднозначные старые значения скрыты. Бот создаёт файл в памяти и не хранит отдельную копию. В файле нет текста сообщений, платежей или данных других пользователей.",
        "export_verdicts": {
            "safe": "Явных угроз не найдено",
            "warning": "Осторожно / неполная проверка",
            "danger": "Опасно",
            "unknown": "Нет данных"
        },
        "history_summary": "Сохранено: {total} · показано: {shown}",
        "history_target_labels": {
            "host": "Домен/адрес",
            "file": "Имя файла",
            "host_or_file": "Домен или имя файла",
            "qr": "QR-код",
            "qr_login": "QR-код входа в Telegram",
            "message_indicator": "Признаки мошенничества в сообщении",
            "unavailable": "Имя не сохранено",
            "redacted": "Имя скрыто"
        }
    },
    "en": {
        "btn_checks": "Check something",
        "btn_protection": "Protection",
        "btn_account": "My account",
        "btn_helpdesk": "Help",
        "btn_my_data": "History & data",
        "btn_how": "How to use the bot",
        "btn_payment_terms": "Payment terms",
        "btn_agreement": "User agreement",
        "btn_policy": "Privacy policy",
        "checks": "<b>Check something</b>\n\nWhat would you like to check? Send a link, file or photo of a QR code directly in chat. For suspicious text, choose “Check a message”.",
        "protection": "<b>Protection</b>\n\nProtect a chat, practise spotting phishing, or open a response checklist if something has already happened.",
        "account_hub": "<b>My account</b>\n\nManage your subscription and invitations, see past checks, or read Premium reviews.",
        "helpdesk": "<b>Help</b>\n\nFind out how checks work, contact support, or meet the people behind AntiScam.",
        "settings": "<b>AntiScam settings</b>\n\nChoose the language, manage news, or read the bot’s policies.",
        "btn_safety": "Safety Center",
        "btn_settings": "Settings",
        "btn_scam": "Check a message",
        "btn_privacy": "Privacy",
        "btn_invite": "Invite friends",
        "btn_done": "Done",
        "btn_reset": "Reset checks",
        "btn_erase": "Erase history",
        "btn_erase_yes": "Erase history",
        "btn_erase_no": "No, keep it",
        "btn_repeat": "Check new text",
        "btn_report_key": "File reports",
        "btn_evidence_guide": "Keep evidence",
        "evidence_guide": "<b>How to keep evidence safely</b>\n\nDon't take risks for a screenshot: if money is at risk, contact your bank first; if a device may be compromised, use another trusted device.\n\n<b>1. Keep originals.</b> Don't delete messages or receipts. Save screenshots with dates and sender names without opening suspect attachments or links again.\n\n<b>2. Record facts.</b> In a private note, record when it happened, what happened, and the amount and transaction reference if applicable.\n\n<b>3. Protect personal data.</b> Keep originals private. Before sharing a copy, hide passwords, codes, full card details and unnecessary personal data.\n\n<b>4. Report officially.</b> Use the bank's app, the service's official support channel or its built-in report option. Share only necessary information.\n\nDon't confront the scammer or pay a recovery fee. You don't need to upload evidence to AntiScam.",
        "btn_result_key": "Links, QR, text",
        "result_key": "<b>Reading scan results</b>\n\n<b>Links.</b> We assess address structure and available domain reputation. The site isn't visited: its content and redirects remain unknown.\n\n<b>QR codes.</b> The bot decodes the code. Web addresses found are assessed as links. An unreadable or unknown code can't be treated as safe.\n\n<b>Messages.</b> Requests for codes, passwords or urgent payments are signs to watch for, not proof of fraud or of who sent the message.\n\n<b>Threat database match.</b> Don't open the link. A heuristic warning, such as a look-alike address, is also a reason for caution but may be mistaken.\n\n<b>No matches.</b> Available sources or patterns returned no warning; that doesn't guarantee safety.\n\n<b>No data / incomplete check.</b> There isn't enough information to reach a conclusion. Verify requests through a known contact or official app.",
        "report_key": "<b>Reading a file report</b>\n\n<b>No indicators found.</b> No known signs were found in the material inspected. This is not a guarantee of safety.\n\n<b>Incomplete check.</b> Some content couldn't be read, for example because of a password or a limit. The report can't tell you about the unread part.\n\n<b>Risk indicators found.</b> Don't open the file yet. Read the reasons and contact the sender another way to confirm what they sent.\n\n<b>SHA-256 only.</b> This is a fingerprint used to look up available reputation. It doesn't inspect the archive. No record does not mean the file is safe.\n\n<b>ZIP inventory in the Mini App.</b> Only the ZIP directory (file list) is read on your device, without uploads, extraction or using a scan allowance. Executables and archives are counted by extension; their declared sizes aren't verified. Preview may be unavailable. This is neither SHA-256 nor a detailed server content check.",
        "steps_done": "You've marked all the steps. This is a record of what you did, not a clean bill of health. Uncheck any step to read its advice again.",
        "safety": "<b>What happened?</b>\n\nPick the action closest to your situation. You don't need to send the bot conversations, passwords, codes or payment details.\n\nIf several things happened, use a trusted device. Contact your bank immediately if money is at risk.\n\nChecklist marks stay in the current message, not in your AntiScam profile.",
        "btn_telegram_checkup": "Telegram settings checkup",
        "telegram_checkup": {
            "title": "Telegram settings checkup",
            "intro": "Review these six items yourself. The bot doesn't read or verify Telegram settings; your marks stay in this message.",
            "done": "You've marked every item yourself. This is not a security guarantee: revisit the list after changing phones or settings.",
            "steps": [
                [
                    "Two-step verification",
                    "In security settings, enable two-step verification and check your recovery email."
                ],
                [
                    "Active sessions",
                    "Open Devices or Active Sessions in settings. End unknown sessions without losing your own access."
                ],
                [
                    "Phone and contacts",
                    "In privacy settings, review who can see or find your number and whether contacts are synced."
                ],
                [
                    "Codes and login requests",
                    "Never share login codes or passwords or approve unexpected sign-in requests."
                ],
                [
                    "Automatic file downloads",
                    "Review automatic downloads in your data and storage settings. Don't run unexpected attachments."
                ],
                [
                    "Payments and trusted contacts",
                    "Before sending money, confirm the request via a number you already know or another independent channel."
                ]
            ]
        },
        "web_triage_body": "Pick the action closest to your situation. You don't need to send the bot conversations, passwords, codes or payment details.\n\nIf several things happened, use a trusted device. Contact your bank immediately if money is at risk.\n\nMark the steps yourself. These marks aren't saved to your profile.",
        "web_checkup_intro": "Review these six items yourself. AntiScam doesn't read or verify Telegram settings; your marks aren't saved to your profile.",
        "triage_labels": {
            "link": "Opened a link / QR code",
            "account": "Password, code or unknown login",
            "payment": "Payment or card details",
            "device": "Ran a file / installed an app",
            "unsure": "I'm not sure what happened"
        },
        "triage_now": "What to do right now",
        "triage_followup": "Then follow the relevant steps",
        "triage_unsure": "<b>Not sure which plan to choose?</b>\n\nPause the suspicious conversation and don't agree to new requests while you're unsure. Open the service yourself.\n\n<b>Money or card?</b> Sent money, noticed a charge or shared card details? Contact your bank now.\n\n<b>File or app?</b> If you ran a suspicious file or installed a suspicious app, disconnect that device from the network.\n\n<b>Unknown login?</b> Entered a password, shared a code, approved someone else's login or noticed a new device? Secure the account from a trusted device.\n\n<b>Just a link?</b> Close the page, don't go back through that link and revoke any permissions you gave the site.\n\nChoose a plan below. If several apply, return here after the first.",
        "scam": "<b>Check a message</b>\n\nSend the suspicious text in your next message within 5 minutes. First remove personal information, verification codes, passwords, card numbers and links containing private parameters.\n\nThis mode looks only for common scam indicators in the text. It does not open links or save the text to history. The check counts toward your daily allowance.",
        "scam_wait": "Send plain text without attachments. Remove personal data and secrets first.",
        "scam_found": "<b>Suspicious indicators in the message</b>",
        "scam_none": "<b>No obvious indicators found</b>\n\nNo known patterns matched.",
        "scam_caution": "This is not proof of fraud or safety. Never share passwords or codes; verify money requests via an independent channel.",
        "scam_unknown": "An additional suspicious indicator was found.",
        "btn_data_flow": "What data is sent during a check",
        "data_flow": "<b>Data used in private checks</b>\n\nYour account is linked to your Telegram ID; checks aren't anonymous.\n\n<b>Links and QR.</b> The server receives the address or image you send. For reputation lookups, external databases receive only the public registrable domain or root URL, not subdomains, paths, parameters or your Telegram ID.\n\n<b>Text.</b> Dedicated text checks process messages on the server without sending them to reputation databases or saving text in check history.\n\n<b>Files.</b> Detailed checks temporarily read bytes on the server without execution. In SHA-256 mode, the Mini App computes the digest locally and sends it, name, size, type and any linked report reference. If VirusTotal is configured, only the original file's SHA-256 is sent there. ZIP inventory is read on-device and not sent.\n\nHistory records a shortened target, result and time. Clearing it doesn't delete your original Telegram messages. Never send secrets.",
        "privacy": "<b>History and data</b>\n\nUp to 100 saved records: shortened target (domain or filename), result and UTC time. New checks record the source type (link, file or QR) when known; an unknown type isn't guessed. Message text is not part of check history.\n\nThe private chat offers JSON, a TXT log with non-clickable addresses, and a counts-only TXT summary. Ambiguous old targets are hidden. Activity and its aggregate report for 7/30 UTC calendar days cover only retained records. TXT logs and summaries are also available in the Mini App.\n\nYou can erase this history without affecting your subscription, payments or Telegram messages.",
        "erase_prompt": "<b>Erase check history?</b>\n\nOnly your account's check records will be erased from AntiScam's database. Your subscription, payment records, settings and daily allowance will not change. Telegram messages will remain.\n\nThis cannot be undone. Confirm below; the button expires in 5 minutes.",
        "erase_done": "Check history erased. Other data is unchanged.",
        "erase_cancel": "Erasure cancelled. History was kept.",
        "stale": "This button has expired. Open the screen again.",
        "private_only": "Available only in your own private chat with the bot.",
        "progress": "Your checklist: <b>{count} of {total}</b>",
        "status_free": "Plan: <b>Free</b>\n{remaining} of {limit} checks left today · resets 00:00 UTC",
        "status_paid": "Plan: <b>Premium</b> until {date} UTC\nNo daily check limit",
        "status_unlimited": "Access: <b>No daily limit</b>",
        "ref_progress": "Invites: {progress}/{goal} toward a month of Premium",
        "topics": {
            "link": {
                "title": "Opened a link or QR code",
                "intro": "Close the page. Don't enter new details or approve requests. Opening a page is not proof of compromise.",
                "steps": [
                    [
                        "Close the page",
                        "Open the service yourself using its known app or address. If you already allowed notifications, revoke that permission in your browser."
                    ],
                    [
                        "If you entered a password or code",
                        "On a trusted device, review your account's active sessions. Change the exposed password in the official app and anywhere else you reused it."
                    ],
                    [
                        "If you shared card details",
                        "Don't wait for a charge. Contact your bank via its app or the number on your card and explain what was shared."
                    ],
                    [
                        "If you downloaded a file",
                        "Don't open it. If you already ran a file or installed an app, choose the device checklist in the Safety Center."
                    ]
                ]
            },
            "account": {
                "title": "Password, code or unknown login",
                "intro": "Open the official service on a trusted device. If you're still signed in, end unknown sessions. If you're locked out, start the official recovery process.",
                "steps": [
                    [
                        "Review sessions",
                        "In Telegram: Settings → Devices. Other services have an account security section. Keep your own access."
                    ],
                    [
                        "Secure sign-in",
                        "Change exposed passwords, including anywhere you reused them. Enable two-step verification and check your recovery email and other recovery options."
                    ],
                    [
                        "Recover access",
                        "Use the official recovery process for that service. Never share codes with anyone who offers to restore access for a fee."
                    ],
                    [
                        "Warn your contacts",
                        "Use another communication channel to ask your contacts not to follow links or send money."
                    ]
                ]
            },
            "payment": {
                "title": "Suspicious payment",
                "intro": "Contact your bank or payment provider now using its official app or a known number. Don't wait for another charge or a scan result.",
                "steps": [
                    [
                        "Stop further payments",
                        "Do not send more money or follow new links, even if a refund is promised."
                    ],
                    [
                        "Contact your bank",
                        "Tell them which payment or card details were exposed. Ask about stopping or disputing the payment; recovery isn't guaranteed."
                    ],
                    [
                        "Secure your card",
                        "If card details were exposed, use your bank's official freeze/block controls and follow its instructions."
                    ],
                    [
                        "Keep evidence",
                        "Keep receipts, dates and messages locally. Don't delete the conversation; share evidence only through official channels."
                    ]
                ]
            },
            "device": {
                "title": "Possible device compromise",
                "intro": "If you ran a suspicious file or installed a suspicious app, disconnect that device from the network. Secure money and accounts from another trusted device.",
                "steps": [
                    [
                        "Limit connectivity",
                        "Don't enter any more passwords or codes on the suspect device. Don't grant remote access to anyone."
                    ],
                    [
                        "Secure accounts",
                        "Use another trusted device to change important passwords and end unknown sessions. Start with email and accounts connected to payments."
                    ],
                    [
                        "Check the device",
                        "For a personal device, use built-in security tools or seek professional help. For a work or school device, contact your IT team."
                    ],
                    [
                        "Review access",
                        "After inspection, review applications and permissions. Do not transfer suspicious files to another device."
                    ]
                ]
            }
        },
        "btn_news": "News and alerts",
        "btn_support": "Support",
        "btn_reviews": "Premium reviews",
        "btn_history_export": "Export JSON",
        "export_verify": "Verify your account with /start first.",
        "export_caption": "<b>Check history (JSON)</b>\nRecords: {count} · redacted target names: {redacted}.\nTimestamps are UTC. Ambiguous old targets are omitted. The bot creates the file in memory without keeping a separate copy. The file contains no message text, payments or other users’ data.",
        "export_verdicts": {
            "safe": "No obvious threats found",
            "warning": "Caution / incomplete check",
            "danger": "Dangerous",
            "unknown": "No data"
        },
        "history_summary": "Stored: {total} · shown: {shown}",
        "history_target_labels": {
            "host": "Domain/address",
            "file": "File name",
            "host_or_file": "Domain or file name",
            "qr": "QR code",
            "qr_login": "Telegram sign-in QR code",
            "message_indicator": "Scam indicators in a message",
            "unavailable": "Name not saved",
            "redacted": "Name redacted"
        }
    },
    "uk": {
        "btn_checks": "Перевірити",
        "btn_protection": "Захист",
        "btn_account": "Мій акаунт",
        "btn_helpdesk": "Допомога",
        "btn_my_data": "Історія та дані",
        "btn_how": "Як користуватися",
        "btn_payment_terms": "Умови оплати",
        "btn_agreement": "Угода користувача",
        "btn_policy": "Політика конфіденційності",
        "checks": "<b>Перевірити</b>\n\nЩо потрібно перевірити? Посилання, файл або фото QR-коду можна надіслати просто в чат. Для повідомлення виберіть «Перевірити текст».",
        "protection": "<b>Захист</b>\n\nПідключіть бота до чату, потренуйтеся розпізнавати фішинг або відкрийте план дій, якщо вже щось сталося.",
        "account_hub": "<b>Мій акаунт</b>\n\nТут зібрано підписку, запрошення друзів, історію перевірок та відгуки про Premium.",
        "helpdesk": "<b>Допомога</b>\n\nЯк працюють перевірки, куди звернутися та хто створює AntiScam.",
        "settings": "<b>Налаштування AntiScam</b>\n\nВиберіть мову, налаштуйте новини або відкрийте документи бота.",
        "btn_safety": "Центр безпеки",
        "btn_settings": "Налаштування",
        "btn_scam": "Перевірити текст",
        "btn_privacy": "Конфіденційність",
        "btn_invite": "Запросити друзів",
        "btn_done": "Готово",
        "btn_reset": "Скинути позначки",
        "btn_erase": "Видалити історію",
        "btn_erase_yes": "Видалити історію",
        "btn_erase_no": "Ні, залишити",
        "btn_repeat": "Новий текст",
        "btn_report_key": "Звіт про файл",
        "btn_evidence_guide": "Зберегти докази",
        "evidence_guide": "<b>Як безпечно зберегти докази</b>\n\nНе ризикуйте заради знімка екрана: якщо під загрозою гроші, спершу зв’яжіться з банком; якщо пристрій підозрілий, скористайтеся іншим надійним пристроєм.\n\n<b>1. Збережіть оригінали.</b> Не видаляйте листування й квитанції. Збережіть знімки з датою та іменем відправника, не відкриваючи підозрілий файл чи посилання знову.\n\n<b>2. Запишіть факти.</b> У приватній нотатці вкажіть час, що сталося, суму й номер операції, якщо були.\n\n<b>3. Захистіть дані.</b> Зберігайте оригінали приватно. Перед надсиланням копії приховайте паролі, коди, повні реквізити картки та зайві особисті дані.\n\n<b>4. Повідомте офіційно.</b> Використовуйте застосунок банку, офіційну підтримку сервісу чи штатну кнопку скарги. Передавайте лише потрібні відомості.\n\nНе сперечайтеся з шахраєм і не платіть за «повернення» грошей. Завантажувати матеріали в AntiScam не потрібно.",
        "btn_result_key": "URL, QR, текст",
        "result_key": "<b>Як читати результат перевірки</b>\n\n<b>Посилання.</b> Аналізуємо структуру адреси й доступну репутацію домену. Сам сайт не відвідуємо: вміст і перенаправлення невідомі.\n\n<b>QR-код.</b> Бот розпізнає код і перевіряє знайдені вебадреси як посилання. Невідомий чи непрочитаний код не можна вважати безпечним.\n\n<b>Текст.</b> Шукаємо типові ознаки: прохання про коди, паролі чи терміновий переказ. Це не доводить обман і не підтверджує особу відправника.\n\n<b>Збіг із базою загроз.</b> Не відкривайте посилання. Евристичне попередження (наприклад, схоже написання адреси) також вимагає обережності, але може помилятися.\n\n<b>Немає збігів.</b> У доступних джерелах чи шаблонах ознак не виявлено; це не гарантія безпеки.\n\n<b>Немає даних / перевірка неповна.</b> Відомостей недостатньо для висновку. Перевіряйте прохання через відомий контакт або офіційний застосунок.",
        "report_key": "<b>Як читати звіт про файл</b>\n\n<b>Ознак не знайдено.</b> У перевіреній частині відомих ознак не виявлено. Це не гарантія безпеки.\n\n<b>Перевірено не все.</b> Частина вмісту могла бути захищена паролем або перевищити ліміт. Про непрочитаний вміст висновку немає.\n\n<b>Є ознаки загрози.</b> Поки що не відкривайте файл. Прочитайте причини й уточніть у відправника іншим способом, що саме він надіслав.\n\n<b>Лише SHA-256.</b> Це відбиток файлу для пошуку наявних даних про його репутацію, а не перевірка вмісту архіву. Відсутність даних не означає, що файл безпечний.\n\n<b>Склад ZIP у Mini App.</b> Читається лише таблиця записів ZIP на пристрої, без надсилання, розпакування чи витрати перевірки. Кількість виконуваних файлів і архівів — за розширенням; заявлені розміри не підтверджено. Перегляд може бути недоступний. Це не SHA-256 і не детальна перевірка вмісту на сервері.",
        "steps_done": "Ви позначили всі кроки. Це ваш список дій, а не підтвердження безпеки. Зніміть позначку з потрібного кроку, щоб знову побачити підказку.",
        "safety": "<b>Що сталося?</b>\n\nОберіть дію, схожу на вашу ситуацію. Не потрібно надсилати боту листування, паролі, коди чи платіжні реквізити.\n\nЯкщо ситуацій декілька, користуйтеся надійним пристроєм. Якщо під загрозою гроші, негайно зв’яжіться з банком.\n\nПозначки залишаються в поточному повідомленні, а не в профілі AntiScam.",
        "btn_telegram_checkup": "Перевірка налаштувань Telegram",
        "telegram_checkup": {
            "title": "Перевірка налаштувань Telegram",
            "intro": "Пройдіть ці шість пунктів самостійно. Бот не читає та не перевіряє налаштування Telegram; позначки залишаються в цьому повідомленні.",
            "done": "Ви самостійно позначили всі пункти. Це не гарантія захисту: повторіть перевірку після зміни телефона чи налаштувань.",
            "steps": [
                [
                    "Двоетапна перевірка",
                    "У налаштуваннях безпеки ввімкніть двоетапну перевірку (хмарний пароль). Перевірте пошту відновлення."
                ],
                [
                    "Активні сеанси",
                    "У налаштуваннях відкрийте «Пристрої» або «Активні сеанси». Завершіть невідомі, зберігши свій доступ."
                ],
                [
                    "Номер і контакти",
                    "У розділі конфіденційності перевірте видимість номера, пошук за номером і синхронізацію контактів."
                ],
                [
                    "Коди та запити входу",
                    "Нікому не передавайте коди й пароль; не підтверджуйте несподівані запити на вхід."
                ],
                [
                    "Автозавантаження файлів",
                    "У налаштуваннях даних і сховища перевірте автозавантаження. Не запускайте несподівані вкладення."
                ],
                [
                    "Гроші й надійні контакти",
                    "Перед переказом підтвердьте прохання за відомим вам номером або через інший незалежний канал."
                ]
            ]
        },
        "web_triage_body": "Оберіть дію, схожу на вашу ситуацію. Не потрібно надсилати боту листування, паролі, коди чи платіжні реквізити.\n\nЯкщо ситуацій декілька, користуйтеся надійним пристроєм. Якщо під загрозою гроші, негайно зв’яжіться з банком.\n\nСамостійно позначайте виконане. Ці позначки не зберігаються у профілі.",
        "web_checkup_intro": "Пройдіть ці шість пунктів самостійно. AntiScam не читає та не перевіряє налаштування Telegram; позначки не зберігаються у профілі.",
        "triage_labels": {
            "link": "Перейшли за посиланням / QR",
            "account": "Пароль, код або чужий вхід",
            "payment": "Оплата або дані картки",
            "device": "Запуск файлу / застосунку",
            "unsure": "Не знаю, що саме сталося"
        },
        "triage_now": "Що зробити негайно",
        "triage_followup": "Потім виконайте відповідні кроки",
        "triage_unsure": "<b>Не знаєте, який план обрати?</b>\n\nПрипиніть підозріле спілкування й не погоджуйтеся на нові дії, поки неясно, що сталося. Відкрийте потрібний сервіс самостійно.\n\n<b>Гроші чи картка?</b> Переказали гроші, помітили списання або розкрили реквізити? Негайно зв’яжіться з банком.\n\n<b>Файл чи застосунок?</b> Якщо запускали підозрілий файл чи встановили підозрілий застосунок, від’єднайте цей пристрій від мережі.\n\n<b>Чужий вхід?</b> Ввели пароль, передали код, підтвердили чужий вхід чи помітили невідомий пристрій? Захистіть акаунт із надійного пристрою.\n\n<b>Лише посилання?</b> Закрийте сторінку, не повертайтеся через це посилання та відкличте надані сайту дозволи.\n\nОберіть план. Якщо ситуацій декілька, після першої поверніться до вибору.",
        "scam": "<b>Перевірка повідомлення</b>\n\nПротягом 5 хвилин надішліть наступним повідомленням підозрілий текст. Спершу видаліть особисті дані, коди, паролі, номери карток і посилання з приватними параметрами.\n\nПеревірка шукає характерні ознаки шахрайства лише в тексті. Посилання не відкриваються, текст не зберігається в історії; перевірка зараховується до денного ліміту.",
        "scam_wait": "Потрібен звичайний текст без вкладень. Видаліть особисті дані й секрети.",
        "scam_found": "<b>Підозрілі ознаки в повідомленні</b>",
        "scam_none": "<b>Явних ознак не знайдено</b>\n\nЗбігів із відомими шаблонами не виявлено.",
        "scam_caution": "Це не доказ безпеки чи шахрайства. Не повідомляйте паролі та коди, а прохання про гроші перевіряйте іншим способом.",
        "scam_unknown": "Виявлено додаткову підозрілу ознаку.",
        "btn_data_flow": "Які дані передаються",
        "data_flow": "<b>Дані особистих перевірок</b>\n\nАкаунт пов’язаний із вашим Telegram ID; перевірки не анонімні.\n\n<b>Посилання та QR.</b> Сервер отримує надіслану адресу чи зображення. Під час запиту репутації зовнішні бази отримують лише публічний реєстрований домен або кореневу адресу, без піддомену, шляху, параметрів і Telegram ID.\n\n<b>Текст.</b> Окрема перевірка обробляє текст на сервері, не надсилаючи його базам загроз і не зберігаючи в історії.\n\n<b>Файл.</b> Детальна перевірка тимчасово читає байти на сервері без запуску. У режимі SHA-256 Mini App обчислює відбиток локально й передає його, ім’я, розмір, тип і за потреби зв’язок зі звітом із чату. Якщо VirusTotal налаштовано, туди передається лише SHA-256 оригіналу файлу. Склад ZIP читається на пристрої й не надсилається.\n\nІсторія містить скорочену ціль, результат і час. Її очищення не видаляє початкові повідомлення в Telegram. Не надсилайте секрети.",
        "privacy": "<b>Історія та дані</b>\n\nДо 100 збережених записів: скорочена ціль (домен або назва файлу), результат і час UTC. Для нових перевірок фіксується відомий тип (посилання, файл або QR); невідомий тип не вгадується. Текст повідомлень не потрапляє в історію.\n\nУ приватному чаті доступні JSON, TXT-журнал із неактивними адресами й TXT-підсумок лише з кількістю. Неоднозначні старі цілі приховано. Активність та агрегований звіт за 7/30 календарних днів UTC враховують лише збережені записи. TXT-журнал і підсумки доступні також у Mini App.\n\nВидалення історії не вплине на підписку, платежі чи повідомлення в Telegram.",
        "erase_prompt": "<b>Видалити історію перевірок?</b>\n\nБуде видалено записи перевірок лише вашого акаунта з бази AntiScam. Підписка, платежі, налаштування та денний ліміт не зміняться. Повідомлення в Telegram залишаться.\n\nДію не можна скасувати. Підтвердьте нижче; кнопка діє 5 хвилин.",
        "erase_done": "Історію перевірок видалено. Інші дані не змінено.",
        "erase_cancel": "Видалення скасовано. Історію збережено.",
        "stale": "Ця кнопка застаріла. Відкрийте екран знову.",
        "private_only": "Дія доступна лише у вашому особистому чаті з ботом.",
        "progress": "Ваші позначки: <b>{count} з {total}</b>",
        "status_free": "Тариф: <b>Безкоштовний</b>\nСьогодні залишилося {remaining} з {limit} перевірок · скидання 00:00 UTC",
        "status_paid": "Тариф: <b>Premium</b> до {date} UTC\nПеревірки без денного ліміту",
        "status_unlimited": "Доступ: <b>Без денного ліміту</b>",
        "ref_progress": "Запрошення: {progress}/{goal} до місяця Premium",
        "topics": {
            "link": {
                "title": "Перехід за посиланням або QR-кодом",
                "intro": "Закрийте сторінку. Не вводьте нові дані та не підтверджуйте запити. Сам перехід не доводить, що акаунт зламали.",
                "steps": [
                    [
                        "Закрити сторінку",
                        "Відкрийте сервіс через його відомий застосунок або адресу. Якщо вже дозволили сповіщення, відкличте дозвіл у браузері."
                    ],
                    [
                        "Якщо ввели пароль чи код",
                        "На надійному пристрої перевірте активні сеанси акаунту. Змініть розкритий пароль в офіційному застосунку й усюди, де використовували його повторно."
                    ],
                    [
                        "Якщо передали дані картки",
                        "Не чекайте списання. Зв’яжіться з банком через його застосунок або за номером на картці та поясніть, які дані розкрили."
                    ],
                    [
                        "Якщо завантажили файл",
                        "Не відкривайте його. Якщо вже запускали файл або встановили застосунок, оберіть план для пристрою в Центрі безпеки."
                    ]
                ]
            },
            "account": {
                "title": "Пароль, код або невідомий сеанс",
                "intro": "На надійному пристрої відкрийте офіційний сервіс. Якщо доступ зберігся, завершіть невідомі сеанси; якщо ні, почніть офіційне відновлення.",
                "steps": [
                    [
                        "Перевірити сеанси",
                        "У Telegram — Налаштування → Пристрої. В інших сервісах — розділ безпеки акаунту. Збережіть власний доступ."
                    ],
                    [
                        "Захистити вхід",
                        "Змініть розкриті паролі, зокрема там, де їх використовували повторно. Увімкніть двоетапну перевірку, перевірте пошту та способи відновлення."
                    ],
                    [
                        "Відновити доступ",
                        "Використовуйте способи відновлення самого сервісу. Не передавайте коди тим, хто пропонує повернути доступ за гроші."
                    ],
                    [
                        "Попередити контакти",
                        "Зв’яжіться з близькими іншим способом: попросіть не переходити за посиланнями й не переказувати гроші."
                    ]
                ]
            },
            "payment": {
                "title": "Підозрілий платіж",
                "intro": "Негайно зв’яжіться з банком або платіжним сервісом за відомим номером або в офіційному застосунку. Не чекайте нового списання чи результату перевірки.",
                "steps": [
                    [
                        "Зупинити оплату",
                        "Не переказуйте додаткових грошей і не переходьте за новими посиланнями, навіть якщо обіцяють повернути кошти."
                    ],
                    [
                        "Зв’язатися з банком",
                        "Повідомте про переказ або розкриття реквізитів. Запитайте про можливість зупинити чи оскаржити платіж; повернення не гарантовано."
                    ],
                    [
                        "Захистити картку",
                        "Якщо дані картки розкрито, скористайтеся офіційним блокуванням чи замороженням і дотримуйтеся інструкцій банку."
                    ],
                    [
                        "Зберегти докази",
                        "Збережіть квитанції, дати й повідомлення локально. Не видаляйте листування; передавайте документи лише офіційними каналами."
                    ]
                ]
            },
            "device": {
                "title": "Можливе зараження пристрою",
                "intro": "Якщо запускали підозрілий файл або встановили підозрілий застосунок, від’єднайте цей пристрій від мережі. Захищайте гроші й акаунти з іншого надійного пристрою.",
                "steps": [
                    [
                        "Обмежити зв’язок",
                        "Не вводьте більше паролі чи коди на підозрілому пристрої. Не надавайте нікому віддалений доступ."
                    ],
                    [
                        "Захистити акаунти",
                        "На іншому надійному пристрої змініть важливі паролі й завершіть невідомі сеанси. Почніть із пошти та акаунтів, пов’язаних із платежами."
                    ],
                    [
                        "Перевірити пристрій",
                        "Якщо це особистий пристрій, скористайтеся штатним захистом або допомогою фахівця. Якщо робочий чи навчальний — зверніться до своєї IT-служби."
                    ],
                    [
                        "Переглянути доступи",
                        "Після перевірки перегляньте програми й дозволи. Не переносьте підозрілі файли на інший пристрій."
                    ]
                ]
            }
        },
        "btn_news": "Новини / сповіщення",
        "btn_support": "Підтримка",
        "btn_reviews": "Відгуки про Premium",
        "btn_history_export": "Завантажити JSON",
        "export_verify": "Спершу підтвердьте акаунт через /start.",
        "export_caption": "<b>Історія перевірок (JSON)</b>\nЗаписів: {count} · прихованих імен: {redacted}.\nДати в UTC. Неоднозначні старі значення приховано. Бот створює файл у пам’яті й не зберігає окремої копії. У файлі немає тексту повідомлень, платежів чи даних інших користувачів.",
        "export_verdicts": {
            "safe": "Явних загроз не знайдено",
            "warning": "Обережно / неповна перевірка",
            "danger": "Небезпечно",
            "unknown": "Немає даних"
        },
        "history_summary": "Збережено: {total} · показано: {shown}",
        "history_target_labels": {
            "host": "Домен/адреса",
            "file": "Ім’я файлу",
            "host_or_file": "Домен або ім’я файлу",
            "qr": "QR-код",
            "qr_login": "QR-код входу в Telegram",
            "message_indicator": "Ознаки шахрайства в повідомленні",
            "unavailable": "Ім’я не збережено",
            "redacted": "Ім’я приховано"
        }
    },
    "es": {
        "btn_checks": "Comprobar",
        "btn_protection": "Protección",
        "btn_account": "Mi cuenta",
        "btn_helpdesk": "Ayuda",
        "btn_my_data": "Historial y datos",
        "btn_how": "Cómo usar el bot",
        "btn_payment_terms": "Condiciones de pago",
        "btn_agreement": "Acuerdo de uso",
        "btn_policy": "Política de privacidad",
        "checks": "<b>Comprobar</b>\n\n¿Qué quieres comprobar? Envía un enlace, un archivo o una foto del código QR directamente al chat. Para revisar un mensaje, elige «Comprobar texto».",
        "protection": "<b>Protección</b>\n\nProtege un chat, practica cómo detectar el phishing o abre un plan de acción si ya ha ocurrido algo.",
        "account_hub": "<b>Mi cuenta</b>\n\nConsulta tu suscripción, invitaciones, historial de revisiones y opiniones sobre Premium.",
        "helpdesk": "<b>Ayuda</b>\n\nDescubre cómo funcionan las revisiones, contacta con soporte o conoce a quienes hacen AntiScam.",
        "settings": "<b>Ajustes de AntiScam</b>\n\nElige el idioma, configura las noticias o consulta los documentos del bot.",
        "btn_safety": "Centro de seguridad",
        "btn_settings": "Ajustes",
        "btn_scam": "Comprobar texto",
        "btn_privacy": "Privacidad",
        "btn_invite": "Invitar amigos",
        "btn_done": "Hecho",
        "btn_reset": "Restablecer marcas",
        "btn_erase": "Borrar historial",
        "btn_erase_yes": "Borrar historial",
        "btn_erase_no": "No, conservar",
        "btn_repeat": "Comprobar otro texto",
        "btn_report_key": "Informe de archivo",
        "btn_evidence_guide": "Guardar pruebas",
        "evidence_guide": "<b>Cómo guardar pruebas de forma segura</b>\n\nNo arriesgues nada por una captura: si tu dinero está en riesgo, contacta primero con el banco; si sospechas de un dispositivo, usa otro de confianza.\n\n<b>1. Conserva los originales.</b> No borres mensajes ni recibos. Guarda capturas con la fecha y el nombre del remitente sin volver a abrir archivos o enlaces sospechosos.\n\n<b>2. Anota los hechos.</b> En una nota privada, registra cuándo ocurrió, qué pasó y el importe y referencia del pago, si los hubo.\n\n<b>3. Protege los datos.</b> Guarda los originales en privado. Antes de compartir una copia, oculta contraseñas, códigos, datos completos de tarjetas y datos personales innecesarios.\n\n<b>4. Utiliza canales oficiales.</b> Usa la app del banco, el soporte oficial del servicio o la opción de denunciar. Envía solo la información necesaria.\n\nNo te enfrentes al estafador ni pagues por recuperar el dinero. No hace falta subir pruebas a AntiScam.",
        "btn_result_key": "Enlaces, QR, texto",
        "result_key": "<b>Cómo leer los resultados</b>\n\n<b>Enlaces.</b> Analizamos la estructura de la dirección y la reputación disponible del dominio. No visitamos el sitio: desconocemos su contenido y sus redirecciones.\n\n<b>Códigos QR.</b> El bot lee el código y comprueba las direcciones web como enlaces. No se puede considerar seguro un código desconocido o ilegible.\n\n<b>Texto.</b> Pedir códigos, contraseñas o pagos urgentes es motivo de alerta, no prueba de fraude ni de la identidad del remitente.\n\n<b>Coincidencia con una base de amenazas.</b> No abras el enlace. Una alerta heurística, como una dirección parecida a otra, exige cautela pero puede ser errónea.\n\n<b>Sin coincidencias.</b> Las fuentes o patrones disponibles no dieron alertas; esto no garantiza la seguridad.\n\n<b>Sin datos / análisis incompleto.</b> No hay información suficiente para concluir. Verifica las peticiones por un contacto conocido o la aplicación oficial.",
        "report_key": "<b>Cómo leer el informe de un archivo</b>\n\n<b>Sin indicios conocidos.</b> No se detectaron en la parte analizada. El resultado no garantiza que el archivo sea seguro.\n\n<b>Comprobación incompleta.</b> Parte del contenido no pudo leerse, por ejemplo por una contraseña o un límite. No hay un resultado para esa parte.\n\n<b>Indicios de riesgo.</b> No abras el archivo todavía. Lee los motivos y contacta con el remitente por otra vía para confirmar qué envió.\n\n<b>Solo SHA-256.</b> Es una huella que sirve para consultar la reputación disponible. No se inspecciona el contenido del archivo. Que no haya información no significa que sea seguro.\n\n<b>Contenido ZIP en la Mini App.</b> Solo se lee el índice en el dispositivo, sin enviar ni extraer archivos ni gastar una comprobación. Los ejecutables y archivos comprimidos se cuentan por extensión; los tamaños no se verifican. La vista puede no estar disponible. No es SHA-256 ni un análisis del contenido en servidor.",
        "steps_done": "Has marcado todos los pasos. La lista refleja tus acciones, no confirma que estés a salvo. Desmarca un paso para volver a ver el consejo.",
        "safety": "<b>¿Qué ha pasado?</b>\n\nElige la acción que más se parezca a tu situación. No necesitas enviar al bot conversaciones, contraseñas, códigos ni datos de pago.\n\nSi ocurrieron varias cosas, usa un dispositivo de confianza. Si tu dinero está en riesgo, contacta ya con el banco.\n\nLas marcas quedan en el mensaje actual, no en tu perfil de AntiScam.",
        "btn_telegram_checkup": "Revisión de ajustes de Telegram",
        "telegram_checkup": {
            "title": "Revisión de ajustes de Telegram",
            "intro": "Revisa tú estos seis puntos. El bot no lee ni comprueba tus ajustes de Telegram; las marcas quedan en este mensaje.",
            "done": "Has marcado todos los puntos. Esto no garantiza tu seguridad: repasa la lista al cambiar de móvil o de ajustes.",
            "steps": [
                [
                    "Verificación en dos pasos",
                    "Activa la verificación en dos pasos en los ajustes de seguridad y revisa tu correo de recuperación."
                ],
                [
                    "Sesiones activas",
                    "Abre Dispositivos o Sesiones activas en ajustes. Cierra las desconocidas sin perder tu acceso."
                ],
                [
                    "Teléfono y contactos",
                    "En privacidad, revisa quién ve tu número, quién te encuentra por él y la sincronización de contactos."
                ],
                [
                    "Códigos y nuevos accesos",
                    "No compartas códigos de inicio ni contraseñas; no apruebes accesos inesperados."
                ],
                [
                    "Descarga automática",
                    "Revisa la descarga automática en datos y almacenamiento. No ejecutes archivos adjuntos inesperados."
                ],
                [
                    "Pagos y contactos fiables",
                    "Antes de enviar dinero, confirma la petición por un número que ya conozcas u otro canal independiente."
                ]
            ]
        },
        "web_triage_body": "Elige la acción que más se parezca a tu situación. No necesitas enviar al bot conversaciones, contraseñas, códigos ni datos de pago.\n\nSi ocurrieron varias cosas, usa un dispositivo de confianza. Si tu dinero está en riesgo, contacta ya con el banco.\n\nMarca tú los pasos realizados. Estas marcas no se guardan en tu perfil.",
        "web_checkup_intro": "Revisa tú estos seis puntos. AntiScam no lee ni comprueba tus ajustes de Telegram; las marcas no se guardan en tu perfil.",
        "triage_labels": {
            "link": "Abrí un enlace / código QR",
            "account": "Contraseña, código o acceso ajeno",
            "payment": "Pago o datos de tarjeta",
            "device": "Ejecuté archivo / instalé app",
            "unsure": "No sé qué ha pasado"
        },
        "triage_now": "Qué hacer ahora mismo",
        "triage_followup": "Después, sigue los pasos pertinentes",
        "triage_unsure": "<b>¿No sabes qué plan elegir?</b>\n\nCorta la conversación sospechosa y no aceptes nuevas peticiones mientras no esté claro qué pasó. Abre el servicio por tu cuenta.\n\n<b>¿Dinero o tarjeta?</b> ¿Enviaste dinero, viste un cargo o diste datos de la tarjeta? Contacta ya con tu banco.\n\n<b>¿Archivo o app?</b> Si ejecutaste un archivo sospechoso o instalaste una app sospechosa, desconecta ese dispositivo de la red.\n\n<b>¿Acceso ajeno?</b> ¿Diste una contraseña o código, aprobaste otro acceso o viste un dispositivo desconocido? Protege la cuenta desde un dispositivo de confianza.\n\n<b>¿Solo un enlace?</b> Cierra la página, no vuelvas por ese enlace y revoca los permisos que hayas concedido al sitio.\n\nElige un plan. Si hay varios, vuelve a elegir al acabar el primero.",
        "scam": "<b>Comprobar un mensaje</b>\n\nEnvía el texto sospechoso en tu próximo mensaje dentro de 5 minutos. Antes elimina los datos personales, códigos, contraseñas, números de tarjetas y enlaces con parámetros privados.\n\nEste modo busca indicios comunes de fraude solo en el texto. No abre enlaces ni guarda el texto en el historial. La comprobación cuenta para tu límite diario.",
        "scam_wait": "Envía texto sin archivos adjuntos. Elimina antes los datos personales y secretos.",
        "scam_found": "<b>Indicios sospechosos en el mensaje</b>",
        "scam_none": "<b>No se han encontrado indicios evidentes</b>\n\nNo hay coincidencias con patrones conocidos.",
        "scam_caution": "Esto no demuestra fraude ni seguridad. No compartas contraseñas ni códigos; verifica las solicitudes de dinero por un canal independiente.",
        "scam_unknown": "Se ha encontrado un indicio sospechoso adicional.",
        "btn_data_flow": "Qué datos se envían",
        "data_flow": "<b>Datos de comprobaciones privadas</b>\n\nTu cuenta está vinculada a tu ID de Telegram; las comprobaciones no son anónimas.\n\n<b>Enlaces y QR.</b> El servidor recibe la dirección o imagen que envías. En consultas de reputación, las bases externas reciben solo el dominio público registrable o su URL raíz, sin subdominio, ruta, parámetros ni ID de Telegram.\n\n<b>Texto.</b> La revisión de texto se procesa en el servidor sin enviar el mensaje a bases de amenazas ni guardarlo en el historial.\n\n<b>Archivos.</b> El análisis detallado lee bytes temporalmente en el servidor sin ejecutarlos. En modo SHA-256, la Mini App calcula la huella localmente y envía la huella, nombre, tamaño, tipo y, si procede, la referencia al informe. Si VirusTotal está configurado, recibe solo el SHA-256 del archivo original. El índice ZIP se lee en el dispositivo y no se envía.\n\nEl historial guarda un objetivo abreviado, resultado y fecha. Borrarlo no elimina tus mensajes de Telegram. No envíes secretos.",
        "privacy": "<b>Historial y datos</b>\n\nHasta 100 registros guardados: objetivo abreviado (dominio o nombre de archivo), resultado y hora UTC. En las nuevas comprobaciones se registra el tipo (enlace, archivo o QR) si se conoce; no se adivina si es desconocido. No se guarda el texto de los mensajes en el historial.\n\nEn el chat privado puedes exportar JSON, un registro TXT con direcciones no clicables y un resumen TXT solo con cifras. Se ocultan los objetivos antiguos ambiguos. La actividad y su informe agregado de 7/30 días naturales UTC abarcan solo los registros guardados. Los registros TXT y resúmenes también están en la Mini App.\n\nPuedes borrar el historial sin afectar a tu suscripción, tus pagos ni tus mensajes en Telegram.",
        "erase_prompt": "<b>¿Borrar el historial de comprobaciones?</b>\n\nSolo se borrarán los registros de comprobaciones de tu cuenta de la base de AntiScam. Tu suscripción, pagos, ajustes y límite diario no cambiarán. Los mensajes de Telegram seguirán ahí.\n\nNo se puede deshacer. Confirma abajo; el botón caduca en 5 minutos.",
        "erase_done": "Historial de comprobaciones borrado. Los demás datos no se han modificado.",
        "erase_cancel": "Borrado cancelado. Se ha conservado el historial.",
        "stale": "El botón ha caducado. Abre otra vez la pantalla.",
        "private_only": "Solo disponible en tu propio chat privado con el bot.",
        "progress": "Tu lista: <b>{count} de {total}</b>",
        "status_free": "Plan: <b>Gratis</b>\n{remaining} de {limit} comprobaciones disponibles hoy · reinicio a las 00:00 UTC",
        "status_paid": "Plan: <b>Premium</b> hasta {date} UTC\nSin límite diario de comprobaciones",
        "status_unlimited": "Acceso: <b>Sin límite diario</b>",
        "ref_progress": "Invitaciones: {progress}/{goal} hacia un mes de Premium",
        "topics": {
            "link": {
                "title": "Abrí un enlace o un código QR",
                "intro": "Cierra la página. No introduzcas más datos ni apruebes solicitudes. Abrir una página no demuestra por sí solo que tu cuenta esté comprometida.",
                "steps": [
                    [
                        "Cierra la página",
                        "Abre el servicio con la aplicación o dirección que ya conoces. Si permitiste notificaciones, revoca el permiso en tu navegador."
                    ],
                    [
                        "Si diste una contraseña o código",
                        "Desde un dispositivo de confianza, revisa las sesiones de la cuenta. Cambia la contraseña expuesta en la aplicación oficial y donde la hayas reutilizado."
                    ],
                    [
                        "Si diste datos de la tarjeta",
                        "No esperes a que aparezca un cargo. Contacta con el banco desde su aplicación o llama al número de la tarjeta. Explica qué datos diste."
                    ],
                    [
                        "Si descargaste un archivo",
                        "No lo abras. Si ya lo ejecutaste o instalaste una aplicación, elige el plan para dispositivos en el Centro de seguridad."
                    ]
                ]
            },
            "account": {
                "title": "Contraseña, código o acceso ajeno",
                "intro": "Abre el servicio oficial en un dispositivo de confianza. Si conservas el acceso, cierra las sesiones desconocidas; si no, inicia la recuperación oficial.",
                "steps": [
                    [
                        "Revisar sesiones",
                        "En Telegram: Ajustes → Dispositivos. En otros servicios, busca la sección de seguridad de la cuenta. Conserva tu propio acceso."
                    ],
                    [
                        "Proteger el acceso",
                        "Cambia las contraseñas expuestas también donde las hayas reutilizado. Activa la verificación en dos pasos y revisa el correo y las opciones de recuperación."
                    ],
                    [
                        "Recuperar el acceso",
                        "Usa la recuperación oficial del servicio. No compartas códigos con nadie que ofrezca devolverte el acceso a cambio de dinero."
                    ],
                    [
                        "Avisar a tus contactos",
                        "Usa otro canal de comunicación para pedirles que no abran enlaces ni envíen dinero."
                    ]
                ]
            },
            "payment": {
                "title": "Pago sospechoso",
                "intro": "Contacta ya con tu banco o proveedor de pagos por su aplicación oficial o un número conocido. No esperes otro cargo ni el resultado del análisis.",
                "steps": [
                    [
                        "Detener nuevos pagos",
                        "No envíes más dinero ni abras enlaces nuevos, aunque te prometan una devolución."
                    ],
                    [
                        "Contactar con el banco",
                        "Informa del pago o de los datos expuestos. Pregunta si se puede detener o impugnar el pago; la devolución no está garantizada."
                    ],
                    [
                        "Proteger la tarjeta",
                        "Si se han expuesto los datos de la tarjeta, utiliza los controles oficiales de bloqueo y sigue las instrucciones del banco."
                    ],
                    [
                        "Guardar pruebas",
                        "Guarda recibos, fechas y mensajes localmente. No borres la conversación; comparte las pruebas solo por canales oficiales."
                    ]
                ]
            },
            "device": {
                "title": "Posible infección del dispositivo",
                "intro": "Si ejecutaste un archivo sospechoso o instalaste una app sospechosa, desconecta ese dispositivo de la red. Protege tu dinero y tus cuentas desde otro dispositivo de confianza.",
                "steps": [
                    [
                        "Limitar la conexión",
                        "No introduzcas más contraseñas o códigos en el dispositivo sospechoso. No concedas acceso remoto a nadie."
                    ],
                    [
                        "Proteger las cuentas",
                        "Cambia contraseñas importantes en otro dispositivo de confianza y cierra las sesiones desconocidas. Empieza por el correo y las cuentas vinculadas a pagos."
                    ],
                    [
                        "Revisar el dispositivo",
                        "Para un dispositivo personal, usa la protección integrada o busca ayuda profesional. Si es del trabajo o centro educativo, contacta con tu equipo de TI."
                    ],
                    [
                        "Revisar los permisos",
                        "Después de la revisión, comprueba aplicaciones y permisos. No transfieras archivos sospechosos a otro dispositivo."
                    ]
                ]
            }
        },
        "btn_news": "Noticias / avisos",
        "btn_support": "Soporte",
        "btn_reviews": "Opiniones de Premium",
        "btn_history_export": "Exportar JSON",
        "export_verify": "Verifica primero tu cuenta con /start.",
        "export_caption": "<b>Historial de comprobaciones (JSON)</b>\nRegistros: {count} · nombres ocultos: {redacted}.\nLas fechas están en UTC. Se omiten valores antiguos ambiguos. El bot crea el archivo en la memoria, sin conservar una copia aparte. El archivo no contiene textos de mensajes, pagos ni datos de otros usuarios.",
        "export_verdicts": {
            "safe": "Sin amenazas evidentes",
            "warning": "Precaución / comprobación incompleta",
            "danger": "Peligroso",
            "unknown": "Sin datos"
        },
        "history_summary": "Guardados: {total} · visibles: {shown}",
        "history_target_labels": {
            "host": "Dominio/dirección",
            "file": "Nombre del archivo",
            "host_or_file": "Dominio o nombre de archivo",
            "qr": "Código QR",
            "qr_login": "QR de acceso a Telegram",
            "message_indicator": "Indicios de fraude en un mensaje",
            "unavailable": "Nombre no guardado",
            "redacted": "Nombre oculto"
        }
    }
}
