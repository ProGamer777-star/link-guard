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
        "safety": "<b>Центр безопасности</b>\n\nЕсли что-то уже произошло, начните с подходящего плана действий. Отметьте выполненные шаги. Бот ничего не выполняет за вас и не проверяет, защищён ли аккаунт.",
        "scam": "<b>Проверка сообщения</b>\n\nВ течение 5 минут отправьте следующим сообщением подозрительный текст. До отправки удалите личные данные, коды, пароли, номера карт и ссылки с приватными параметрами.\n\nПроверка ищет характерные признаки мошенничества только в тексте. Ссылки не открываются, текст не записывается в историю; проверка учитывается в дневном лимите.",
        "scam_wait": "Нужен обычный текст без вложений. Удалите личные данные и секреты перед отправкой.",
        "scam_found": "<b>Подозрительные признаки в сообщении</b>",
        "scam_none": "<b>Явные признаки не найдены</b>\n\nПо известным шаблонам не обнаружено совпадений.",
        "scam_caution": "Это не доказательство безопасности или мошенничества. Не сообщайте пароли и коды и уточняйте просьбы о деньгах по независимому каналу.",
        "scam_unknown": "Обнаружен дополнительный подозрительный признак.",
        "privacy": "<b>История и данные</b>\n\nПосмотрите последние проверки или скачайте историю в JSON: до 100 записей с доменом или именем файла, результатом и временем UTC. Текст сообщений в историю не попадает.\n\nИсторию можно удалить отдельно. Подписка, платежи и сообщения в Telegram при этом сохранятся.",
        "erase_prompt": "<b>Удалить историю проверок?</b>\n\nБудут удалены записи проверок из базы AntiScam только вашего аккаунта. Подписка, платежи, настройки и дневной лимит не изменятся. Сообщения в Telegram также останутся.\n\nДействие нельзя отменить. Подтвердите удаление ниже (кнопка действует 5 минут).",
        "erase_done": "История проверок удалена. Остальные данные не изменены.",
        "erase_cancel": "Удаление отменено. История сохранена.",
        "stale": "Эта кнопка устарела. Откройте нужный экран заново.",
        "private_only": "Действие доступно только в вашем личном чате с ботом.",
        "progress": "Отмечено: {count} из {total}. Это ваши отметки, а не диагностика.",
        "status_free": "Тариф: <b>Бесплатный</b>\nСегодня осталось {remaining} из {limit} проверок · сброс 00:00 UTC",
        "status_paid": "Тариф: <b>Premium</b> до {date} UTC\nПроверки без дневного лимита",
        "status_unlimited": "Доступ: <b>Без дневного лимита</b>",
        "ref_progress": "Приглашения: {progress}/{goal} до месяца Premium",
        "topics": {
            "account": {
                "title": "Доступ к аккаунту",
                "intro": "Подозреваете, что кто-то вошёл в ваш Telegram?",
                "steps": [
                    [
                        "Проверить сеансы",
                        "На доверенном устройстве откройте Настройки → Устройства. Завершите неизвестные сеансы, не теряя собственный доступ."
                    ],
                    [
                        "Защитить вход",
                        "Включите или обновите облачный пароль и проверьте доступ к почте восстановления. Никому не передавайте коды."
                    ],
                    [
                        "Восстановить доступ",
                        "Если не можете войти, используйте официальные способы восстановления Telegram, не сторонние сервисы."
                    ],
                    [
                        "Предупредить контакты",
                        "Свяжитесь с близкими другим способом: попросите не следовать ссылкам и не переводить деньги."
                    ]
                ]
            },
            "payment": {
                "title": "Подозрительный платёж",
                "intro": "Уже совершили перевод или раскрыли платёжные данные?",
                "steps": [
                    [
                        "Остановить оплату",
                        "Не переводите дополнительные деньги и не переходите по новым ссылкам, даже если обещают возврат."
                    ],
                    [
                        "Связаться с банком",
                        "Откройте официальный банковский сервис или позвоните по проверенному номеру. Сообщите о подозрительной операции."
                    ],
                    [
                        "Защитить карту",
                        "Если данные карты раскрыты, воспользуйтесь официальной блокировкой/заморозкой и следуйте инструкциям банка."
                    ],
                    [
                        "Сохранить доказательства",
                        "Сохраните квитанции и сообщения локально. Спросите у банка о порядке оспаривания операции."
                    ]
                ]
            },
            "device": {
                "title": "Подозрительное устройство",
                "intro": "Открыли опасный файл или заметили неизвестное приложение?",
                "steps": [
                    [
                        "Ограничить связь",
                        "Если подозреваете активное заражение, отключите сеть на устройстве. Не вводите там новые пароли или коды."
                    ],
                    [
                        "Защитить аккаунты",
                        "На другом доверенном устройстве смените важные пароли и завершите неизвестные сеансы."
                    ],
                    [
                        "Проверить устройство",
                        "Используйте штатные средства безопасности или обратитесь к специалисту. Не устанавливайте «антивирус» по присланной ссылке."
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
        "safety": "<b>Safety Center</b>\n\nIf something has already happened, choose a response checklist and mark the steps you have taken. The bot takes no actions for you and cannot verify that your account is secure.",
        "scam": "<b>Check a message</b>\n\nSend the suspicious text in your next message within 5 minutes. First remove personal information, verification codes, passwords, card numbers and links containing private parameters.\n\nThis mode looks only for common scam indicators in the text. It does not open links or save the text to history. The check counts toward your daily allowance.",
        "scam_wait": "Send plain text without attachments. Remove personal data and secrets first.",
        "scam_found": "<b>Suspicious indicators in the message</b>",
        "scam_none": "<b>No obvious indicators found</b>\n\nNo known patterns matched.",
        "scam_caution": "This is not proof of fraud or safety. Never share passwords or codes; verify money requests via an independent channel.",
        "scam_unknown": "An additional suspicious indicator was found.",
        "privacy": "<b>History and data</b>\n\nView recent checks or download your history as JSON: up to 100 records with a domain or filename, result and UTC time. Message text is not part of check history.\n\nYou can erase this history without affecting your subscription, payments or Telegram messages.",
        "erase_prompt": "<b>Erase check history?</b>\n\nOnly your account's check records will be erased from AntiScam's database. Your subscription, payment records, settings and daily allowance will not change. Telegram messages will remain.\n\nThis cannot be undone. Confirm below; the button expires in 5 minutes.",
        "erase_done": "Check history erased. Other data is unchanged.",
        "erase_cancel": "Erasure cancelled. History was kept.",
        "stale": "This button has expired. Open the screen again.",
        "private_only": "Available only in your own private chat with the bot.",
        "progress": "Checked off: {count} of {total}. These are your marks, not a diagnosis.",
        "status_free": "Plan: <b>Free</b>\n{remaining} of {limit} checks left today · resets 00:00 UTC",
        "status_paid": "Plan: <b>Premium</b> until {date} UTC\nNo daily check limit",
        "status_unlimited": "Access: <b>No daily limit</b>",
        "ref_progress": "Invites: {progress}/{goal} toward a month of Premium",
        "topics": {
            "account": {
                "title": "Account access",
                "intro": "Think someone signed in to your Telegram?",
                "steps": [
                    [
                        "Review sessions",
                        "On a trusted device, open Settings → Devices. End unknown sessions without losing your own access."
                    ],
                    [
                        "Secure sign-in",
                        "Enable or update your two-step password and verify recovery email access. Never share codes."
                    ],
                    [
                        "Recover access",
                        "If you are locked out, use Telegram's official recovery methods, not a third-party service."
                    ],
                    [
                        "Warn your contacts",
                        "Use another communication channel to ask your contacts not to follow links or send money."
                    ]
                ]
            },
            "payment": {
                "title": "Suspicious payment",
                "intro": "Already sent money or shared payment details?",
                "steps": [
                    [
                        "Stop further payments",
                        "Do not send more money or follow new links, even if a refund is promised."
                    ],
                    [
                        "Contact your bank",
                        "Open your official banking app or use a verified phone number. Report the suspicious transaction."
                    ],
                    [
                        "Secure your card",
                        "If card details were exposed, use your bank's official freeze/block controls and follow its instructions."
                    ],
                    [
                        "Keep evidence",
                        "Save receipts and messages locally. Ask your bank about disputing the transaction."
                    ]
                ]
            },
            "device": {
                "title": "Suspicious device",
                "intro": "Opened a dangerous file or noticed an unfamiliar app?",
                "steps": [
                    [
                        "Limit connectivity",
                        "If you suspect an active infection, disconnect the device from the network and avoid entering passwords or codes."
                    ],
                    [
                        "Secure accounts",
                        "On a different trusted device, change important passwords and end unknown sessions."
                    ],
                    [
                        "Check the device",
                        "Use built-in security tools or seek professional help. Do not install an 'antivirus' from a link sent to you."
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
        "safety": "<b>Центр безпеки</b>\n\nЯкщо щось уже сталося, оберіть план дій і позначайте виконані кроки. Бот нічого не виконує за вас і не перевіряє, чи захищений акаунт.",
        "scam": "<b>Перевірка повідомлення</b>\n\nПротягом 5 хвилин надішліть наступним повідомленням підозрілий текст. Спершу видаліть особисті дані, коди, паролі, номери карток і посилання з приватними параметрами.\n\nПеревірка шукає характерні ознаки шахрайства лише в тексті. Посилання не відкриваються, текст не зберігається в історії; перевірка зараховується до денного ліміту.",
        "scam_wait": "Потрібен звичайний текст без вкладень. Видаліть особисті дані й секрети.",
        "scam_found": "<b>Підозрілі ознаки в повідомленні</b>",
        "scam_none": "<b>Явних ознак не знайдено</b>\n\nЗбігів із відомими шаблонами не виявлено.",
        "scam_caution": "Це не доказ безпеки чи шахрайства. Не повідомляйте паролі та коди, а прохання про гроші перевіряйте іншим способом.",
        "scam_unknown": "Виявлено додаткову підозрілу ознаку.",
        "privacy": "<b>Історія та дані</b>\n\nПерегляньте останні перевірки або завантажте історію у форматі JSON: до 100 записів із доменом або назвою файлу, результатом і часом UTC. Текст повідомлень не потрапляє в історію.\n\nВидалення історії не вплине на підписку, платежі чи повідомлення в Telegram.",
        "erase_prompt": "<b>Видалити історію перевірок?</b>\n\nБуде видалено записи перевірок лише вашого акаунта з бази AntiScam. Підписка, платежі, налаштування та денний ліміт не зміняться. Повідомлення в Telegram залишаться.\n\nДію не можна скасувати. Підтвердьте нижче; кнопка діє 5 хвилин.",
        "erase_done": "Історію перевірок видалено. Інші дані не змінено.",
        "erase_cancel": "Видалення скасовано. Історію збережено.",
        "stale": "Ця кнопка застаріла. Відкрийте екран знову.",
        "private_only": "Дія доступна лише у вашому особистому чаті з ботом.",
        "progress": "Позначено: {count} з {total}. Це ваші позначки, а не діагностика.",
        "status_free": "Тариф: <b>Безкоштовний</b>\nСьогодні залишилося {remaining} з {limit} перевірок · скидання 00:00 UTC",
        "status_paid": "Тариф: <b>Premium</b> до {date} UTC\nПеревірки без денного ліміту",
        "status_unlimited": "Доступ: <b>Без денного ліміту</b>",
        "ref_progress": "Запрошення: {progress}/{goal} до місяця Premium",
        "topics": {
            "account": {
                "title": "Доступ до акаунта",
                "intro": "Підозрюєте, що хтось увійшов у ваш Telegram?",
                "steps": [
                    [
                        "Перевірити сеанси",
                        "На довіреному пристрої відкрийте Налаштування → Пристрої. Завершіть невідомі сеанси, не втрачаючи власного доступу."
                    ],
                    [
                        "Захистити вхід",
                        "Увімкніть чи оновіть хмарний пароль і перевірте доступ до пошти відновлення. Нікому не передавайте коди."
                    ],
                    [
                        "Відновити доступ",
                        "Якщо не можете увійти, використовуйте офіційні способи відновлення Telegram, а не сторонні сервіси."
                    ],
                    [
                        "Попередити контакти",
                        "Зв’яжіться з близькими іншим способом: попросіть не переходити за посиланнями й не переказувати гроші."
                    ]
                ]
            },
            "payment": {
                "title": "Підозрілий платіж",
                "intro": "Уже здійснили переказ або розкрили платіжні дані?",
                "steps": [
                    [
                        "Зупинити оплату",
                        "Не переказуйте додаткових грошей і не переходьте за новими посиланнями, навіть якщо обіцяють повернути кошти."
                    ],
                    [
                        "Зв’язатися з банком",
                        "Відкрийте офіційний застосунок банку або зателефонуйте за перевіреним номером. Повідомте про підозрілу операцію."
                    ],
                    [
                        "Захистити картку",
                        "Якщо дані картки розкрито, скористайтеся офіційним блокуванням чи замороженням і дотримуйтеся інструкцій банку."
                    ],
                    [
                        "Зберегти докази",
                        "Збережіть квитанції та повідомлення локально. Запитайте в банку про порядок оскарження операції."
                    ]
                ]
            },
            "device": {
                "title": "Підозрілий пристрій",
                "intro": "Відкрили небезпечний файл або помітили невідомий застосунок?",
                "steps": [
                    [
                        "Обмежити зв’язок",
                        "Якщо підозрюєте активне зараження, від’єднайте пристрій від мережі. Не вводьте там паролі чи коди."
                    ],
                    [
                        "Захистити акаунти",
                        "На іншому довіреному пристрої змініть важливі паролі та завершіть невідомі сеанси."
                    ],
                    [
                        "Перевірити пристрій",
                        "Скористайтеся штатними засобами безпеки або зверніться до фахівця. Не встановлюйте «антивірус» за надісланим посиланням."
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
        "safety": "<b>Centro de seguridad</b>\n\nSi ya ha ocurrido algo, elige una lista de actuación y marca los pasos realizados. El bot no actúa por ti ni puede verificar que tu cuenta esté protegida.",
        "scam": "<b>Comprobar un mensaje</b>\n\nEnvía el texto sospechoso en tu próximo mensaje dentro de 5 minutos. Antes elimina los datos personales, códigos, contraseñas, números de tarjetas y enlaces con parámetros privados.\n\nEste modo busca indicios comunes de fraude solo en el texto. No abre enlaces ni guarda el texto en el historial. La comprobación cuenta para tu límite diario.",
        "scam_wait": "Envía texto sin archivos adjuntos. Elimina antes los datos personales y secretos.",
        "scam_found": "<b>Indicios sospechosos en el mensaje</b>",
        "scam_none": "<b>No se han encontrado indicios evidentes</b>\n\nNo hay coincidencias con patrones conocidos.",
        "scam_caution": "Esto no demuestra fraude ni seguridad. No compartas contraseñas ni códigos; verifica las solicitudes de dinero por un canal independiente.",
        "scam_unknown": "Se ha encontrado un indicio sospechoso adicional.",
        "privacy": "<b>Historial y datos</b>\n\nConsulta las últimas revisiones o descarga el historial en JSON: hasta 100 registros con el dominio o nombre de archivo, el resultado y la hora UTC. No se guarda el texto de los mensajes en el historial.\n\nPuedes borrar el historial sin afectar a tu suscripción, tus pagos ni tus mensajes en Telegram.",
        "erase_prompt": "<b>¿Borrar el historial de comprobaciones?</b>\n\nSolo se borrarán los registros de comprobaciones de tu cuenta de la base de AntiScam. Tu suscripción, pagos, ajustes y límite diario no cambiarán. Los mensajes de Telegram seguirán ahí.\n\nNo se puede deshacer. Confirma abajo; el botón caduca en 5 minutos.",
        "erase_done": "Historial de comprobaciones borrado. Los demás datos no se han modificado.",
        "erase_cancel": "Borrado cancelado. Se ha conservado el historial.",
        "stale": "El botón ha caducado. Abre otra vez la pantalla.",
        "private_only": "Solo disponible en tu propio chat privado con el bot.",
        "progress": "Marcado: {count} de {total}. Son tus marcas, no un diagnóstico.",
        "status_free": "Plan: <b>Gratis</b>\n{remaining} de {limit} comprobaciones disponibles hoy · reinicio a las 00:00 UTC",
        "status_paid": "Plan: <b>Premium</b> hasta {date} UTC\nSin límite diario de comprobaciones",
        "status_unlimited": "Acceso: <b>Sin límite diario</b>",
        "ref_progress": "Invitaciones: {progress}/{goal} hacia un mes de Premium",
        "topics": {
            "account": {
                "title": "Acceso a la cuenta",
                "intro": "¿Crees que alguien ha entrado en tu Telegram?",
                "steps": [
                    [
                        "Revisar sesiones",
                        "En un dispositivo de confianza, abre Ajustes → Dispositivos. Cierra las sesiones desconocidas sin perder tu propio acceso."
                    ],
                    [
                        "Proteger el acceso",
                        "Activa o actualiza la contraseña de verificación en dos pasos y comprueba el correo de recuperación. No compartas códigos."
                    ],
                    [
                        "Recuperar el acceso",
                        "Si no puedes entrar, usa los métodos oficiales de recuperación de Telegram, no servicios de terceros."
                    ],
                    [
                        "Avisar a tus contactos",
                        "Usa otro canal de comunicación para pedirles que no abran enlaces ni envíen dinero."
                    ]
                ]
            },
            "payment": {
                "title": "Pago sospechoso",
                "intro": "¿Ya enviaste dinero o compartiste datos de pago?",
                "steps": [
                    [
                        "Detener nuevos pagos",
                        "No envíes más dinero ni abras enlaces nuevos, aunque te prometan una devolución."
                    ],
                    [
                        "Contactar con el banco",
                        "Abre la aplicación oficial del banco o llama a un número verificado. Informa de la operación sospechosa."
                    ],
                    [
                        "Proteger la tarjeta",
                        "Si se han expuesto los datos de la tarjeta, utiliza los controles oficiales de bloqueo y sigue las instrucciones del banco."
                    ],
                    [
                        "Guardar pruebas",
                        "Guarda recibos y mensajes localmente. Pregunta al banco cómo impugnar la operación."
                    ]
                ]
            },
            "device": {
                "title": "Dispositivo sospechoso",
                "intro": "¿Abriste un archivo peligroso o viste una aplicación desconocida?",
                "steps": [
                    [
                        "Limitar la conexión",
                        "Si sospechas una infección activa, desconecta el dispositivo de la red. Evita introducir contraseñas o códigos."
                    ],
                    [
                        "Proteger las cuentas",
                        "En otro dispositivo de confianza, cambia las contraseñas importantes y cierra las sesiones desconocidas."
                    ],
                    [
                        "Revisar el dispositivo",
                        "Usa las herramientas de seguridad integradas o pide ayuda profesional. No instales un antivirus desde un enlace recibido."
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
