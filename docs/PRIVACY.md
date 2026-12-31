# AntiScam · Privacy policy · 2026-12-31.3

Further information: [Telegram’s privacy policy](https://telegram.org/privacy), [bot platform terms](https://telegram.org/tos/bot-developers) and [data protection rights where the GDPR applies](https://commission.europa.eu/law/law-topic/data-protection/information-individuals_en).

## ru
### Политика конфиденциальности: что получает бот
Telegram доставляет боту ваши сообщения, числовой ID, язык и, если указан, @username. Railway размещает приложение и его рабочую базу. Для работы сервиса оператор хранит ID и доступное имя пользователя, настройки, статус проверки, версию и время принятия документов, счётчики использования и состояние Premium. Проверки частоты запросов и капча помогают пресекать автоматические злоупотребления.

В Mini App Telegram передаёт серверу подписанные данные входа (ID, доступное имя и технические поля). Сервер проверяет подпись и срок действия, затем использует тот же аккаунт, лимиты и настройки. Поля авторизации не публикуются и не добавляются в историю. Материал, который вы сами выбираете для веб-проверки, передаётся по HTTPS на сервер проекта; файлы и QR обрабатываются временно, без постоянного хранения исходных файлов. Правила репутационных запросов те же, что в боте.

Тексты для отдельной проверки на мошенничество и изображения с QR обрабатываются на сервере бота, не отправляются как есть в репутационные сервисы и не записываются как переписка в историю проверок. Если вы подключили чат или добавили бота в группу, он получает сообщения в пределах разрешений Telegram. Предупреждение может быть видно собеседнику или группе; режим подключённого чата можно изменить. Отключите бота в Telegram, чтобы остановить проверку будущих сообщений из этого чата.

### Что уходит наружу и что остаётся в истории
Бот не открывает присланную страницу. Если адрес подходит для внешней проверки, службы RDAP, URLhaus, urlscan.io и, при наличии ключей, Google Safe Browsing и VirusTotal получают только публичный регистрируемый домен или его корневой адрес. Поддомен, путь, параметры, фрагмент, текст сообщения и Telegram ID не включаются в такой запрос. Изображение с QR не передаётся; распознанная веб-ссылка проверяется по этим же правилам.

При явной проверке файлов до 20 МиБ бот временно читает байты и содержимое поддерживаемых архивов в памяти, не записывая и не запуская их. В Mini App такие файлы передаются на сервер по HTTPS; у файлов до 4 ГиБ большего размера отпечаток SHA-256 вычисляется на устройстве. Имена прочитанных и подозрительных вложений и краткий отчёт доступны только в личном отчёте до 30 минут. При наличии настройки VirusTotal туда передаётся только SHA-256 исходного файла, не его содержимое и не вложения.

В истории остаётся до 100 последних записей на аккаунт: время, результат и сокращённая цель, например домен или имя файла. В личном чате можно выгрузить историю в JSON или очистить её. Это не удаляет сообщения из Telegram и не стирает платежи, настройки и обращения.

### Покупки, поддержка и ваши права
Для начисления Premium и возвратов хранятся связь платежа с ID, номер операции Telegram, сумма в Stars, срок и статус. Бот не получает номер вашей карты. Для бонусов хранятся связи приглашений и начисления. Для поддержки после подтверждения сохраняются ваш ID, текст обращения, ответы, сроки и статусы; их видите вы и владелец, а не другие пользователи или назначенные администраторы. Не присылайте личные данные без необходимости.

Рассылки новостей (шаблонные и ручные) выключены по умолчанию. Подписку можно отключить в настройках; служебные сообщения, например ответ поддержки, от неё не зависят. Отзыв о покупке доброволен. Оценка видна публично, текст — после модерации, без ID и @username. Внутри базы отзыв связан с ID для проверки покупки; по самому тексту вас всё же могут узнать. Свой отзыв можно изменить или удалить.

Сведения о покупках, доступе, приглашениях и поддержке хранятся отдельно от истории; единого автоматического срока удаления для них нет. Обработка нужна для запрошенного сервиса, безопасности и разрешения споров; платежные записи могут понадобиться по закону. Запросить копию, исправление, ограничение или удаление данных можно у оператора через поддержку; при необходимости он уточнит, какой аккаунт ваш и какие записи нельзя удалить. Где применимо, вы можете возразить против обработки, запросить перенос данных или пожаловаться в орган защиты данных. Принятие документов не подписывает вас на новости и не публикует отзыв.

## en
### Privacy policy: what reaches the bot
Telegram delivers your messages, numeric user ID, language and, if set, username to the bot. Railway hosts the application and its working database. To provide the service, the operator keeps your ID and available username, preferences, verification status, document version and acceptance time, usage counts and Premium status. Rate checks and CAPTCHA help prevent automated abuse.

In the Mini App, Telegram supplies signed login data (ID, available name and technical fields) to the server. The server verifies the signature and age, then uses the same account, limits and preferences. Authorization fields are not published or included in scan history. Material you select for a web check is sent over HTTPS to the project server; files and QR images are processed temporarily without persistent storage of the original files. The same reputation-query rules apply as in the bot.

Text submitted to the dedicated scam-message checker and images submitted for QR decoding are processed on the bot server. They are not sent as such to reputation services or saved as conversations in scan history. When you connect a chat or add the bot to a group, it receives messages within the permissions Telegram grants. The other party or group may see an alert; you can change the alert mode for a connected chat. Disconnect the bot in Telegram to stop future checks in that chat.

### External checks and your history
The bot does not visit the submitted page. For eligible URLs, RDAP services, URLhaus, urlscan.io and, when keys are configured, Google Safe Browsing and VirusTotal receive just the public registrable domain or its root URL. The query excludes subdomains, paths, query strings, fragments, message text and Telegram IDs. The QR image is not shared; decoded web links follow the same rules.

For an explicit file check up to 20 MiB, the bot temporarily reads bytes and supported archive members in memory, without writing or executing them. The Mini App sends these files over HTTPS; larger files up to 4 GiB are hashed on-device. Names of inspected or suspicious members and a short report are available only in the private report for up to 30 minutes. If VirusTotal is configured, only the original file SHA-256 is sent, not its contents or members.

Scan history holds up to 100 recent entries per account: time, result and a limited target such as a domain or filename. In private chat you can export history as JSON or clear it. This does not erase messages on Telegram, payment records, settings or support tickets.

### Purchases, support and your choices
To deliver Premium and handle refunds, the bot keeps the payer’s ID, Telegram charge reference, Stars amount, access period and status. It does not get your card number. Invitations and rewards are linked to account IDs. Once you confirm a support request, your ID, ticket text, replies, times and status are stored; you and the owner can view these records, not other users or delegated admins. Do not include unnecessary personal details.

News broadcasts (template and manual) are off by default. You can unsubscribe in settings; service messages, such as a support reply, are separate. A purchase review is optional. Its rating is public, its text only after moderation, without your ID or username. Your ID is linked internally to verify the purchase; what you write may still identify you. You can change or delete your review.

Payments, access, referrals and tickets persist separately from scan history; there is no single automatic deletion deadline for them. Processing supports the service you request, fraud prevention and dispute handling; payment records may also be required by law. Contact the operator through support to request a copy, correction, restriction or deletion. The operator may need to verify your account and explain what must be kept. Where applicable, you can object, request portability or complain to a data protection authority. Accepting these documents does not subscribe you to news or publish a review.

## uk
### Політика конфіденційності: які дані отримує бот
Telegram передає боту ваші повідомлення, числовий ID, мову та, за наявності, @username. На Railway розміщені застосунок і його робоча база даних. Для роботи сервісу оператор зберігає ID і доступне ім’я користувача, налаштування, стан перевірки, версію документів і час прийняття, лічильники використання та стан Premium. Обмеження частоти запитів і капча допомагають запобігати автоматичним зловживанням.

У Mini App Telegram передає серверу підписані дані входу (ID, доступне ім’я та технічні поля). Сервер перевіряє підпис і строк дії та використовує той самий акаунт, ліміти й налаштування. Поля авторизації не публікуються і не додаються до історії. Матеріал, який ви обираєте для вебперевірки, передається через HTTPS на сервер проєкту; файли й QR обробляються тимчасово без постійного зберігання оригіналів. Правила репутаційних запитів такі самі, як у боті.

Тексти, надіслані для окремої перевірки повідомлень на шахрайство, та зображення з QR обробляються на сервері бота. Їх не передають як є до репутаційних сервісів і не записують як листування в історію перевірок. Коли ви підключаєте чат або додаєте бота до групи, він отримує повідомлення в межах дозволів Telegram. Попередження можуть бачити співрозмовник чи група; режим сповіщень підключеного чату можна змінити. Відключіть бота в Telegram, щоб припинити подальші перевірки в цьому чаті.

### Зовнішні перевірки й історія
Бот не відкриває надіслану сторінку. Для придатних адрес служби RDAP, URLhaus, urlscan.io і, за наявності ключів, Google Safe Browsing та VirusTotal отримують лише публічний реєстрований домен або його кореневу адресу. Піддомен, шлях, параметри, фрагмент, текст повідомлення та Telegram ID не входять до цього запиту. Зображення з QR не передається; розпізнані вебпосилання перевіряються за тими ж правилами.

Під час явної перевірки файлів до 20 МіБ бот тимчасово читає байти та вкладення підтримуваних архівів у пам’яті без запису чи запуску. Mini App передає такі файли через HTTPS; більші файли до 4 ГіБ хешуються на пристрої. Імена прочитаних і підозрілих вкладень та короткий звіт доступні лише в особистому звіті до 30 хвилин. Якщо налаштовано VirusTotal, туди надсилається лише SHA-256 початкового файлу, не вміст чи вкладення.

В історії зберігається до 100 останніх записів на обліковий запис: час, результат і скорочена ціль, наприклад домен чи ім’я файлу. В особистому чаті історію можна експортувати у JSON чи очистити. Це не видаляє повідомлення в Telegram, платіжні записи, налаштування чи звернення.

### Покупки, підтримка й ваші права
Для надання Premium і повернень зберігаються ID платника, номер операції Telegram, сума в Stars, строк доступу й статус. Бот не отримує номера картки. Запрошення та винагороди пов’язані з ID. Після підтвердження звернення зберігаються ваш ID, текст, відповіді, час і статус; ці записи бачите ви та власник, а не інші користувачі чи призначені адміністратори. Не надсилайте зайвих особистих даних.

Розсилка новин вимкнена за замовчуванням. Відписатися можна в налаштуваннях; службові повідомлення, наприклад відповіді підтримки, надходять окремо. Відгук про покупку добровільний. Оцінка публічна, текст з’являється після модерації, без ID та @username. Для перевірки покупки відгук пов’язаний з ID у базі; за змістом вас усе ж можуть упізнати. Свій відгук можна змінити або видалити.

Записи про покупки, доступ, запрошення та звернення зберігаються окремо від історії; спільного автоматичного строку видалення для них немає. Обробка потрібна для замовленого сервісу, захисту від зловживань та вирішення спорів; закон може вимагати зберігати платіжні записи. Через підтримку можна попросити в оператора копію даних, виправлення, обмеження обробки чи видалення. Оператор може перевірити належність облікового запису й пояснити, які записи треба залишити. Якщо це передбачено законом, ви можете заперечити проти обробки, попросити перенести дані чи поскаржитися органу захисту даних. Прийняття документів не підписує вас на новини й не публікує відгук.

## es
### Política de privacidad: qué recibe el bot
Telegram entrega al bot tus mensajes, identificador numérico, idioma y, si lo has configurado, nombre de usuario. Railway aloja la aplicación y su base de datos. Para prestar el servicio, el operador guarda el identificador, el nombre de usuario disponible, las preferencias, el estado de verificación, la versión y la hora de aceptación de los documentos, los contadores de uso y el estado de Premium. Los límites de frecuencia y el CAPTCHA ayudan a impedir el abuso automatizado.

En la Mini App, Telegram facilita al servidor datos de acceso firmados (identificador, nombre disponible y campos técnicos). El servidor verifica la firma y la antigüedad y usa la misma cuenta, límites y preferencias. Los campos de autorización no se publican ni se incluyen en el historial. El material que elijas para una comprobación web se envía por HTTPS al servidor del proyecto; los archivos e imágenes QR se procesan temporalmente sin almacenar de forma persistente los originales. Se aplican las mismas reglas de consulta de reputación que en el bot.

El texto enviado al comprobador de mensajes fraudulentos y las imágenes para leer códigos QR se procesan en el servidor del bot. No se envían como tales a servicios de reputación ni se guardan como conversaciones en el historial de comprobaciones. Si conectas un chat o añades el bot a un grupo, recibirá los mensajes que permitan los permisos de Telegram. La otra persona o el grupo pueden ver las alertas; puedes cambiar el modo de aviso de un chat conectado. Desconecta el bot en Telegram para detener futuras comprobaciones en ese chat.

### Consultas externas e historial
El bot no visita la página enviada. Para las direcciones aptas, los servicios RDAP, URLhaus, urlscan.io y, si hay claves configuradas, Google Safe Browsing y VirusTotal reciben solo el dominio público registrable o su URL raíz. La consulta no incluye subdominios, rutas, parámetros, fragmentos, mensajes ni identificadores de Telegram. La imagen QR no se comparte; los enlaces web que contiene se comprueban con las mismas reglas.

En una revisión explícita de archivos de hasta 20 MiB, el bot lee temporalmente los bytes y elementos de comprimidos admitidos en memoria, sin escribirlos ni ejecutarlos. Mini App envía estos archivos por HTTPS; los mayores de hasta 4 GiB se calculan por hash en el dispositivo. Los nombres de elementos revisados o sospechosos y el resumen están disponibles solo en el informe privado hasta 30 minutos. Si VirusTotal está configurado, recibe únicamente el SHA-256 del archivo original, no su contenido ni elementos.

El historial conserva hasta 100 entradas recientes por cuenta: hora, resultado y un dato limitado, como el dominio o nombre de archivo. Puedes exportarlo en formato JSON o borrarlo en el chat privado. Esto no borra mensajes de Telegram, pagos, ajustes ni solicitudes de soporte.

### Compras, soporte y tus derechos
Para conceder Premium y tramitar reembolsos, el bot conserva el identificador del comprador, la referencia del cargo de Telegram, el importe en Stars, el plazo y el estado del acceso. No recibe tu número de tarjeta. Las invitaciones y recompensas se asocian a las cuentas. Al confirmar una solicitud de soporte, se guardan tu identificador, el texto, las respuestas, las fechas y el estado; tú y el propietario podéis verlos, pero no otros usuarios ni administradores delegados. Evita indicar datos personales innecesarios.

Las noticias están desactivadas por defecto. Puedes darte de baja en ajustes; los mensajes de servicio, como las respuestas de soporte, son independientes. Publicar una reseña de una compra es opcional. La puntuación es pública y el texto se publica tras la moderación, sin identificador ni nombre de usuario. Internamente se conserva el vínculo con tu cuenta para verificar la compra; lo que escribas podría identificarte. Puedes cambiar o eliminar tu reseña.

Los pagos, el acceso, las invitaciones y las solicitudes de soporte se conservan aparte del historial y no tienen un plazo único de borrado automático. El tratamiento permite prestar el servicio solicitado, evitar abusos y resolver reclamaciones; algunas obligaciones legales pueden exigir conservar registros de pagos. Puedes pedir al operador mediante soporte una copia, rectificación, limitación o eliminación de datos. Puede ser necesario verificar tu cuenta y explicar qué registros deben conservarse. Cuando corresponda, puedes oponerte, solicitar la portabilidad o reclamar ante una autoridad de protección de datos. Aceptar los documentos no activa las noticias ni publica reseñas.
