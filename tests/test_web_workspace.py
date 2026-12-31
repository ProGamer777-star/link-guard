"""Optional actual-browser checks for the Mini App; all requests stay in Playwright mocks.

Run: ANTISCAM_CHROMIUM=/path/to/chromium python -m unittest discover -s tests -p test_web_workspace.py -v
The production bot, Telegram, payments and reputation services are never contacted.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
APP = "http://127.0.0.1:8083"
SIGNED_FIXTURE = "#tgWebAppData=offline-fixture"
CAP = 650 * 1024**2
SESSION = {
    "user": {"id": 1, "first_name": "Тест", "lang": "ru"},
    "accepted": True, "verified": True, "is_admin": False, "file_content_limit": CAP,
    "account": {"free_daily": 30, "remaining": 22, "premium": False},
    "history": [{"target": "example.test", "verdict": "warning", "created": 1700000000},
                {"target": "alpha.pdf", "verdict": "safe", "created": 1700000001},
                {"target": "missing.zip", "verdict": "unknown", "created": 1700000002}],
    "referral": {"progress": 2, "goal": 5}, "settings": {"news": False,"alert_mode":"chat"}, "plans": [],
}


@unittest.skipUnless(os.environ.get("ANTISCAM_CHROMIUM"), "opt-in local Chromium smoke tests")
class TestWebWorkspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ["ANTISCAM_CHROMIUM"],
                                             args=["--no-sandbox", "--disable-dev-shm-usage"])
        cls.html = (ROOT / "web/index.html").read_text()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844},
                                            reduced_motion="reduce", timezone_id="Europe/Moscow", accept_downloads=True)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(4500)
        self.calls = []
        self.errors = []
        self.handler = None
        self.locale_available = True
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.route("**/*", self.route)

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.errors, [])

    def route(self, route):
        u = urlparse(route.request.url)
        if u.netloc != "127.0.0.1:8083":
            route.abort()
            return
        if u.path == "/":
            route.fulfill(content_type="text/html; charset=utf-8", body=self.html)
            return
        if u.path == "/locale.js":
            if self.locale_available:
                route.fulfill(content_type="application/javascript",body=(ROOT/"web/locale.js").read_text())
            else:
                route.fulfill(status=404,body="")
            return
        if u.path in ("/zip-inventory-worker.js","/sha256-worker.js"):
            route.fulfill(content_type="application/javascript",body=(ROOT/"web"/u.path[1:]).read_text())
            return
        if u.path=="/safety-view.js":
            asset=ROOT/"web"/u.path[1:]
            if asset.exists():
                route.fulfill(content_type="application/javascript",body=asset.read_text())
            else:
                route.fulfill(status=404,body="")
            return
        if not u.path.startswith("/api/"):
            route.fulfill(status=404, body="")
            return
        self.calls.append(u.path)
        self.assertEqual(route.request.headers["x-telegram-init-data"], "offline-fixture")
        if self.handler and self.handler(route, u.path):
            return
        if u.path == "/api/session":
            body = SESSION
        elif u.path == "/api/history/report":
            fmt = route.request.post_data_json["format"]
            body = {"filename": "antiscam-history.txt" if fmt == "report" else "antiscam-summary.txt",
                    "text": "Личный отчёт: example[.]test" if fmt == "report" else "Всего проверок: 3"}
        elif u.path == "/api/upload":
            body = {"verdict": "unknown", "title": "Проверка неполная", "flags": [], "history": SESSION["history"],
                    "file": {"name": "note.txt", "size": 6, "sha256": "a" * 64, "inspection": {
                        "complete": False, "files": 1, "skipped": 1, "reviewed": [],
                        "archives": 0, "expanded": 6, "entries": 2, "finding_count": 0}}}
        else:
            self.fail(f"unexpected API call: {u.path}")
        route.fulfill(json=body)

    def open(self, query="", signed=True):
        self.page.goto(APP + "/" + query + (SIGNED_FIXTURE if signed else ""))
        self.page.wait_for_function(
            "document.querySelector('#session-pill').textContent === " + json.dumps("TELEGRAM" if signed else "НЕТ ВХОДА")
        )

    def shot(self, name):
        folder = os.environ.get("ANTISCAM_WEB_SHOTS")
        if folder:
            Path(folder).mkdir(exist_ok=True, parents=True)
            self.page.screenshot(path=str(Path(folder) / (name + ".png")))

    def test_mobile_layout_tabs_and_accessible_modal(self):
        self.open()
        pg = self.page
        for width in (320, 390, 768, 1440):
            pg.set_viewport_size({"width": width, "height": 844})
            self.assertTrue(pg.locator("#home h1").is_visible())
            self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(pg.locator(".sweep-line").evaluate("n => getComputedStyle(n).animationName"), "none")
            self.shot("home-" + str(width))
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.locator("#tab-link").focus()
        pg.keyboard.press("ArrowRight")
        self.assertEqual(pg.locator("#tab-text").get_attribute("aria-selected"), "true")
        pg.locator("#value").fill("Тест")
        pg.locator("#tab-text").click()
        self.assertEqual(pg.locator("#value").input_value(), "Тест")
        pg.locator("#example").click()
        self.assertIn("не проверка", pg.locator("#result").inner_text())
        self.assertEqual(self.calls, ["/api/session"])
        pg.locator("#tab-file").click()
        pg.locator("#example").click()
        self.assertTrue(pg.locator("#modal").is_visible())
        pg.keyboard.press("Tab")
        self.assertTrue(pg.locator("#modal .close").evaluate("n=>n===document.activeElement"))
        pg.keyboard.press("Escape")
        self.assertTrue(pg.locator("#example").evaluate("n=>n===document.activeElement"))

    def test_history_filters_download_clipboard_fallback(self):
        self.open()
        pg = self.page
        pg.locator("#home-history [data-page=history]").click()
        self.assertEqual(pg.locator("#all-history .history-row").count(), 3)
        pg.locator("#history-filter").select_option("risk")
        self.assertEqual(pg.locator("#all-history .history-row strong").all_text_contents(), ["example.test"])
        pg.locator("#history-query").fill("nothing")
        self.assertIn("Ничего не найдено", pg.locator("#all-history").inner_text())
        pg.get_by_role("button", name="Сбросить фильтры").click()
        pg.locator("#history-query").fill("ALPHA")
        self.assertEqual(pg.locator("#all-history .history-row strong").all_text_contents(), ["alpha.pdf"])
        pg.locator("#history-query").fill("")
        self.shot("history-390")
        pg.locator("#history-report").click()
        self.assertIn("example[.]test", pg.locator(".export-preview").input_value())
        with pg.expect_download() as downloaded:
            pg.locator("#modal-ok").click()
        self.assertEqual(downloaded.value.suggested_filename, "antiscam-history.txt")
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "report.txt"
            downloaded.value.save_as(target)
            self.assertEqual(target.read_text(), "Личный отчёт: example[.]test")
        pg.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('disabled')}}})")
        pg.locator("#history-summary").click()
        pg.wait_for_function("document.querySelector('#modal.open #modal-title')?.textContent === 'Сводка проверок'")
        self.assertEqual(pg.locator(".export-preview").input_value(), "Всего проверок: 3")
        pg.get_by_role("button", name="Скопировать текст").click()
        self.assertIn("выделен", pg.locator("#toast").inner_text())
        self.assertEqual(self.calls.count("/api/history/report"), 2)

    def test_file_deep_link_selection_scope_and_result(self):
        self.open("?tool=file")
        pg = self.page
        self.assertTrue(pg.locator("#scan").is_visible())
        self.assertEqual(pg.locator("#tab-file").get_attribute("aria-selected"), "true")
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        cases = [(0,"file","invalid"),(10*1024**2,"qr","qr"),(10*1024**2+1,"qr","invalid"),
                 (CAP,"file","content"),(CAP+1,"file","hash"),(4*1024**3,"file","hash"),(4*1024**3+1,"file","invalid")]
        for size, mode, expected in cases:
            self.assertEqual(pg.evaluate("([s,m])=>fileSelection(s,m,contentLimit()).kind", [size, mode]), expected)
        pg.locator("#file-value").set_input_files({"name":"note.txt","mimeType":"text/plain","buffer":b"hello!"})
        self.assertIn("Проверка содержимого", pg.locator("#file-preflight").inner_text())
        self.assertEqual(self.calls, ["/api/session"])
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#result.neutral")
        self.assertIn("Содержимое проверено частично", pg.locator("#result").inner_text())
        pg.locator("#result .report-detail summary").first.click()
        self.assertEqual(pg.locator("#result .file-hash").text_content(), "a"*64)
        self.shot("file-result-390")
        self.assertEqual(self.calls, ["/api/session", "/api/upload"])

    def test_guest_and_file_context_take_priority(self):
        self.open("?file=private-context&tool=file", signed=False)
        self.assertEqual(self.calls, [])
        self.assertTrue(self.page.locator("#home").is_visible())
        self.page.locator("#home-history [data-page=history]").click()
        self.assertTrue(self.page.locator("#history-report").is_disabled())
        self.assertTrue(self.page.locator("#history-summary").is_disabled())

    def test_signed_connection_can_retry_after_temporary_failure_without_relaunch(self):
        requests = []
        def handler(route, path):
            if path != "/api/session":
                return False
            requests.append(path)
            if len(requests) == 1:
                route.fulfill(status=503, json={"error":"service_unavailable","message":"Сервис временно недоступен."})
            else:
                route.fulfill(json=SESSION)
            return True
        self.handler = handler
        pg = self.page
        pg.goto(APP + "/" + SIGNED_FIXTURE)
        pg.wait_for_selector("#session-retry")
        self.assertIn("Не удалось подключиться",pg.locator("#session-title").inner_text())
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator("#session-retry").click()
        pg.wait_for_function("document.querySelector('#session-pill').textContent==='TELEGRAM'")
        self.assertEqual(requests, ["/api/session", "/api/session"])
        self.assertTrue(pg.locator("#session-retry").is_hidden())
        self.assertIn(SIGNED_FIXTURE,pg.url)

    def test_large_retry_after_cancel_and_bounds(self):
        self.open("?tool=file")
        pg = self.page
        self.assertEqual(pg.evaluate("[retryDelay('2',0), retryDelay('99999',0), retryDelay(null,1), retryDelay('Thu, 01 Jan 1970 00:00:15 GMT',0,10000)]"),
                         [2000, None, 3000, 5000])
        def chunks(route, path):
            if path == "/api/file/large/start":
                route.fulfill(json={"token":"fixture","chunk_size":8,"size":5})
            elif path == "/api/file/large/chunk":
                route.fulfill(status=429, headers={"Retry-After":"25"}, json={"message":"Позже"})
            elif path == "/api/file/large/cancel":
                route.fulfill(json={"cancelled":True})
            else:
                return False
            return True
        self.handler = chunks
        pg.evaluate("""() => {
          const root=document.querySelector('#result');root.className='result open';
          const hint=document.createElement('p');root.replaceChildren(hint);
          window.testUpload=largeFileScan(new File(['hello'],'a.txt'),hint,root).then(()=>null,e=>e.message)
        }""")
        pg.wait_for_function("document.querySelector('#result').textContent.includes('25 сек.')")
        pg.get_by_role("button", name="Отменить загрузку").click()
        self.assertEqual(pg.evaluate("window.testUpload"), "Загрузка отменена.")
        self.assertEqual(self.calls, ["/api/session","/api/file/large/start","/api/file/large/chunk","/api/file/large/cancel"])

    def test_large_retry_reuses_confirmed_offset_and_finishes_once(self):
        from time import monotonic
        self.open("?tool=file")
        offsets, times = [], []
        def chunks(route, path):
            if path == "/api/file/large/start":
                route.fulfill(json={"token":"fixture","chunk_size":3,"size":5})
            elif path == "/api/file/large/chunk":
                offset=int(route.request.headers["x-upload-offset"]);offsets.append(offset);times.append(monotonic())
                if len(offsets) == 1:
                    route.fulfill(status=503, headers={"Retry-After":"1"}, body="temporary")
                else:
                    route.fulfill(json={"received": min(5,offset+3)})
            elif path == "/api/file/large/finish":
                route.fulfill(json={"verdict":"unknown","title":"Проверка неполная","flags":[],
                                     "file":{"name":"a.txt","size":5,"sha256":None,"inspection":None}})
            else:
                return False
            return True
        self.handler = chunks
        result = self.page.evaluate("""async() => {
          const root=document.querySelector('#result');root.className='result open';
          const hint=document.createElement('p');root.replaceChildren(hint);
          return await largeFileScan(new File(['hello'],'a.txt'),hint,root)
        }""")
        self.assertEqual(result["verdict"],"unknown")
        self.assertEqual(result["file"]["size"],5)
        self.assertEqual(offsets, [0,0,3]);self.assertGreaterEqual(times[1]-times[0],.95)
        self.assertEqual(self.calls.count("/api/file/large/finish"), 1)
        self.assertNotIn("/api/file/large/cancel", self.calls)

    def test_premium_home_is_subscription_not_upsell(self):
        def premium(route, path):
            if path != "/api/session":
                return False
            account = dict(SESSION["account"], premium=True, premium_until=4102444800)
            route.fulfill(json=dict(SESSION, account=account))
            return True
        self.handler = premium
        self.open()
        pg = self.page
        self.assertEqual(pg.locator("#home-plan-label").inner_text(), "Твоя подписка")
        self.assertIn("2100", pg.locator("#home-plan-note").inner_text())
        pg.get_by_role("button", name="Посмотреть подписку").click()
        self.assertTrue(pg.locator("#account").is_visible())
        self.assertIn("2100", pg.locator("#profile-plan").inner_text())

    def test_copy_current_scan_without_raw_inputs_or_private_metadata(self):
        self.open("?tool=file")
        pg = self.page
        fixture = {"verdict": "warning",
                   "title": "Обнаружены признаки риска или проверка неполная.",
                   "description":"raw-description-private 938721345",
                   "flags":[{"level":"warning","text":"Зашифрованные вложения не проверены"},
                            {"level":"info","text":"Архивы: 1; прочитано файлов: 3; пропусков: 1"},
                            {"level":"warning","text":"urlscan.io: 2 malicious scans"},
                            {"level":"warning","text":"secret https://raw-input.test/?token=priv-query&user=938721345"},
                            {"level":"warning","text":"User 938721345"}],
                   "file":{"name":"private-filename.zip","size":12,"sha256":"b"*64,
                           "inspection":{"complete":False,"files":3,"archives":1,"entries":4,"skipped":1,
                                         "expanded":12,"finding_count":4,
                                         "findings":[{"name":"secret-member.txt","text":"Зашифрованные вложения не проверены"},
                                                     {"name":"personal-data.doc","text":"src-private text"}],
                                         "reviewed":[{"name":"personal-data.doc","size":12}]},
                           "reputation":{"malicious":2,"timeout":1, "rawId":938721345}},
                   "history":SESSION["history"],"account":SESSION["account"]}
        def result(route,path):
            if path == "/api/upload":
                route.fulfill(json=fixture)
                return True
            return False
        self.handler = result
        pg.locator("#file-value").set_input_files({"name":"private-filename.zip","mimeType":"application/zip","buffer":b"hello world!"})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#copy-current-report")
        # No implicit copy before explicit user action. Clipboard unavailability
        # must preserve the safe text in a selectable modal, not fail silently.
        pg.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('disabled')}}})")
        self.assertFalse(pg.locator("#modal").is_visible())
        pg.locator("#copy-current-report").click()
        pg.wait_for_selector("#modal.open .export-preview")
        report = pg.locator(".export-preview").input_value()
        self.assertIn("Статическая проверка неполная", report)
        self.assertIn("Прочитано файлов: 3", report)
        self.assertIn("Пропусков: 1", report)
        self.assertIn("Зашифрованные вложения не проверены", report)
        self.assertIn("urlscan[.]io: 2 malicious scans", report)
        self.assertIn("SHA-256: " + "b"*64, report)
        self.assertIn("Не включено формулировок: 2", report)
        self.assertIn("не гарантирует безопасность", report)
        for private in ("priv-query","raw-input.test","938721345","private-filename.zip","secret-member.txt","personal-data.doc","src-private", "raw-description-private"):
            self.assertNotIn(private, report)
        self.assertLess(len(report), 6000)
        self.assertEqual(self.calls, ["/api/session", "/api/upload"])
        pg.get_by_role("button", name="Скопировать текст").click()
        self.assertIn("выделен", pg.locator("#toast").inner_text())
        pg.keyboard.press("Escape")
        self.assertTrue(pg.locator("#copy-current-report").evaluate("n=>n===document.activeElement"))
        pg.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.copiedReport=text}}})")
        pg.locator("#copy-current-report").click()
        pg.wait_for_function("typeof window.copiedReport === 'string'")
        self.assertEqual(pg.evaluate("window.copiedReport"), report)
        self.assertIn("Отчёт проверки скопирован", pg.locator("#toast").inner_text())
        # The visible full report is untouched; the shortened copy never affects the scan.
        pg.locator("#result .report-detail summary").first.click()
        self.assertIn("secret-member.txt",pg.locator("#result .report-detail").inner_text())
        pg.locator("#tab-link").click()
        self.assertEqual(pg.locator("#copy-current-report").count(), 0)
        pg.locator("#example").click()
        self.assertEqual(pg.locator("#copy-current-report").count(), 0)
        self.assertEqual(self.calls, ["/api/session", "/api/upload"])

    def test_current_report_scopes_and_bounds(self):
        self.open()
        pg = self.page
        result = pg.evaluate("""() => {
            const digest='c'.repeat(64),base={verdict:'unknown',flags:[]};
            const report = f=>currentReport({...base,file:f},'file');
            return {hash:report({size:1073741824,sha256:digest}),
                    metadata:report({size:1073741824,sha256:'private?token=redacted'}),
                    complete:report({size:6,sha256:digest,inspection:{complete:true,files:1,skipped:0}}),
                    absent:report({size:6,inspection:{complete:false,files:null,skipped:'3',finding_count:-3}}),
                    many:currentReport({...base,flags:Array.from({length:500},()=>({level:'warning',text:'Зашифрованные вложения не проверены'}))},'link')};
        }""")
        self.assertIn("Содержимое не проверено; оценка только метаданных",result["hash"])
        self.assertIn("SHA-256: "+"c"*64,result["hash"])
        self.assertIn("оценка только по метаданным",result["metadata"])
        self.assertNotIn("redacted",result["metadata"])
        self.assertIn("Содержимое проверено статически",result["complete"])
        self.assertIn("Пропусков: 0",result["complete"])
        self.assertIn("Прочитано файлов: нет данных",result["absent"])
        self.assertIn("Пропусков: нет данных",result["absent"])
        self.assertIn("Не включено формулировок: 468",result["many"])
        self.assertEqual(result["many"].count("Зашифрованные вложения не проверены"), 32)

    def test_saved_locale_all_pages_and_language_change(self):
        pg = self.page
        language = "en"
        settings_calls = []
        raw = "пользовательский текст / Не переводить"
        def locales(route, path):
            nonlocal language
            if path == "/api/session":
                route.fulfill(json=dict(SESSION,user=dict(SESSION["user"],lang=language,first_name=raw),
                                        history=[{"target":raw,"verdict":"warning","created":1700000000}]))
                return True
            if path == "/api/settings":
                patch=route.request.post_data_json
                settings_calls.append(patch)
                if "lang" in patch:
                    language=patch["lang"]
                route.fulfill(json={"lang":language,"settings":dict(SESSION["settings"],**{k:v for k,v in patch.items() if k!="lang"})})
                return True
            if path == "/api/support/list":
                route.fulfill(json={"items":[],"page":0,"more":False,"limits":{"available":True,"new_remaining":3,
                                    "followup_remaining":6,"new_limit":3,"followup_limit":6,"window_sec":86400,"max_text":1200}})
                return True
            if path == "/api/reviews/list":
                route.fulfill(json={"counts":{str(n):0 for n in range(1,6)},"total":0,
                                    "items":[],"page":0,"more":False,"own":None,"can_review":False})
                return True
            if path == "/api/check":
                route.fulfill(json={"verdict":"warning","title":"localized title supplied by the backend",
                                    "flags":[{"level":"warning","text":raw}],"history":[]})
                return True
            return False
        self.handler=locales
        self.open()
        pg.wait_for_function("document.documentElement.lang === 'en'")
        self.assertEqual(pg.locator("#home h1").inner_text(),"Check materials")
        pg.locator("#tab-text").click()
        pg.locator("#value").fill(raw)
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#result.warn")
        self.assertIn(raw,pg.locator("#result").inner_text())
        self.assertIn("localized title supplied by the backend",pg.locator("#result").inner_text())
        pg.locator(".mobile-nav [data-page=account]").click()
        self.assertEqual(pg.locator("#profile-name").inner_text(),raw)
        pg.locator("#account [data-page=settings]").click()
        self.assertEqual(pg.locator("#user-lang").input_value(),"en")
        for code, headings in (
            ("es",("Comprobar contenido","Protección","Mi cuenta","Ajustes","Ayuda")),
            ("uk",("Перевірка матеріалів","Захист","Мій акаунт","Налаштування","Допомога")),
            ("ru",("Проверка материалов","Защита","Мой аккаунт","Настройки","Помощь")),
        ):
            pg.locator("#user-lang").select_option(code)
            pg.wait_for_function("(l)=>document.documentElement.lang===l",arg=code)
            pg.wait_for_function("!document.querySelector('#user-lang').disabled")
            self.assertEqual(pg.locator("#user-lang").input_value(), code)
            for view, expected in zip(("home","safety","account","settings","help"),headings):
                self.assertEqual(pg.locator(f"#{view} h1").text_content(),expected)
            self.assertEqual(pg.locator("#value").input_value(),raw)
            self.assertEqual(pg.locator("#copy-current-report").count(),0)
            for width in (320,390,1440):
                pg.set_viewport_size({"width":width,"height":844})
                for view in ("home","scan","history","safety","account","settings","help","support","reviews"):
                    pg.evaluate("(view)=>navigate(view)",view)
                    self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"),width,(code,view,width))
                if width==320:
                    self.shot("locale-"+code+"-320")
            pg.set_viewport_size({"width":390,"height":844})
            pg.evaluate("navigate('settings')")
        self.assertEqual(settings_calls,[{"lang":"es"},{"lang":"uk"},{"lang":"ru"}])
        self.assertEqual(self.calls.count("/api/check"),1)

    def test_locale_backend_errors_captcha_and_missing_locale_asset(self):
        pg=self.page
        # The first session is an unverified Spanish account. Consent/verification
        # is still enforced, and errors use localized codes instead of backend prose.
        def onboarding(route,path):
            if path=="/api/session":
                route.fulfill(json=dict(SESSION,user=dict(SESSION["user"],lang="es"),verified=False))
                return True
            if path=="/api/captcha/issue":
                route.fulfill(status=429,headers={"Retry-After":"2"},json={"error":"captcha_wait","message":"Подожди 2 сек."})
                return True
            return False
        self.handler=onboarding
        self.open()
        pg.wait_for_function("document.documentElement.lang === 'es'")
        self.assertIn("Confirma que eres una persona",pg.locator("#captcha-panel").inner_text())
        pg.wait_for_function("document.querySelector('#captcha-status').textContent.includes('Demasiadas')")
        self.assertNotIn("Подожди",pg.locator("#captcha-status").inner_text())
        pg.evaluate("navigate('settings')")
        self.assertTrue(pg.locator("#user-lang").is_disabled())
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        self.assertNotIn("/api/settings",self.calls)
        # Missing static locale asset must leave the Russian app and session working.
        self.locale_available=False
        self.handler=None
        self.open('?fresh=1')
        self.assertEqual(pg.locator("#home h1").inner_text(),"Проверка материалов")
        self.assertTrue(pg.locator("#user-lang").is_disabled())

    def test_unlimited_plan_distinct_from_paid_premium(self):
        def unlimited(route,path):
            if path!="/api/session":
                return False
            account=dict(SESSION["account"],premium=True,plan_kind="unlimited",premium_until=0)
            route.fulfill(json=dict(SESSION,account=account,plans=[{"months":1,"stars":50}]))
            return True
        self.handler=unlimited
        self.open()
        pg=self.page
        self.assertEqual(pg.locator("#remaining").inner_text(),"∞")
        self.assertEqual(pg.locator("#home-plan-label").inner_text(),"Доступ без лимита")
        pg.locator("#home-plan-open").click()
        self.assertIn("Доступ без дневного лимита",pg.locator("#profile-plan").inner_text())
        self.assertNotIn("Premium",pg.locator("#profile-plan").inner_text())
        self.assertFalse(pg.locator("#buy").is_visible())
        self.assertFalse(pg.locator("#plans").is_visible())

    def test_activity_is_bounded_and_filter_independent(self):
        from datetime import date,timedelta
        pg=self.page
        calls=[]
        def activity(route,path):
            if path!="/api/history/activity":
                return False
            days=route.request.post_data_json["days"];calls.append(days)
            start=date(2026,12,31)-timedelta(days=days-1)
            daily={(start+timedelta(days=i)).isoformat():0 for i in range(days)}
            daily["2026-12-31"]=3
            route.fulfill(json={"activity":{"start":start.isoformat(),"end":"2026-12-31","days":days,
                                             "daily":daily,"totals":{"safe":1,"warning":1,"danger":0,"unknown":1}}})
            return True
        self.handler=activity
        self.open()
        self.assertEqual(calls,[])
        pg.locator("#home-history [data-page=history]").click()
        pg.locator("#activity-panel > summary").click()
        pg.wait_for_selector(".activity-total")
        self.assertEqual(pg.locator(".activity-total").inner_text(),"3")
        self.assertEqual(pg.locator(".activity-bar").count(),7)
        pg.locator('[data-period="30"]').click()
        pg.wait_for_function("document.querySelectorAll('.activity-bar').length===30")
        pg.locator('[data-period="7"]').click()
        pg.wait_for_function("document.querySelectorAll('.activity-bar').length===7")
        pg.locator("#history-query").fill("no matches")
        self.assertEqual(calls,[7,30])
        self.assertEqual(pg.locator(".activity-total").inner_text(),"3")
        self.assertIn("100",pg.locator(".activity-note").inner_text())
        pg.locator(".activity-day-list summary").click()
        self.assertEqual(pg.locator(".activity-day-list li").count(),7)
        self.shot("activity-390")
        self.assertIsNone(pg.evaluate("validateActivity({days:7,start:'2026-12-25',end:'2026-12-31',daily:{},totals:{}},7)"))

    def test_real_local_zip_metadata_preview_does_not_consume_checks(self):
        import io,zipfile
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("private-folder/","")
            z.writestr("private-folder/secret-notes.txt","plain text")
            z.writestr("private-nested.zip","placeholder metadata example")
            z.writestr("private-example.exe",b"not an executable")
        self.open("?tool=file")
        pg=self.page
        pg.locator("#file-value").set_input_files({"name":"private-selected.zip","mimeType":"application/zip","buffer":archive.getvalue()})
        self.assertEqual(self.calls,["/api/session"])
        pg.locator("#zip-preview-button").click()
        pg.wait_for_selector(".zip-preview .file-grid")
        cells={small:strong for small,strong in zip(pg.locator(".zip-preview .file-cell small").all_text_contents(),pg.locator(".zip-preview .file-cell strong").all_text_contents())}
        self.assertEqual(cells["Записей в оглавлении"],"4")
        self.assertEqual(cells["Файлов"],"3")
        self.assertEqual(cells["Папок"],"1")
        self.assertEqual(cells["Исполняемых файлов по расширению"],"1")
        self.assertEqual(cells["Вложенных архивов по расширению"],"1")
        self.assertNotIn("secret-notes",pg.locator(".zip-preview").inner_text())
        self.assertIn("не результат проверки безопасности",pg.locator(".zip-preview").inner_text())
        self.assertEqual(self.calls,["/api/session"])
        self.assertFalse(pg.locator("#scanform [type=submit]").is_disabled())
        self.shot("zip-preview-390")
        pg.locator("#file-value").set_input_files({"name":"note.txt","mimeType":"text/plain","buffer":b"new"})
        self.assertEqual(pg.locator(".zip-preview").count(),0)
        self.assertEqual(self.calls,["/api/session"])

    def test_zip_preview_cancel_terminates_and_ignores_stale_data(self):
        self.open("?tool=file")
        pg=self.page
        pg.evaluate("""() => {
            window.reviewWorkers=[];
            window.Worker=class {
              constructor(){window.reviewWorkers.push(this)}
              postMessage(message){this.file=message.file}
              terminate(){this.terminated=true}
            };
        }""")
        pg.locator("#file-value").set_input_files({"name":"test.zip","mimeType":"application/zip","buffer":b"fixture"})
        pg.locator("#zip-preview-button").click()
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator("#zip-preview-button").click()
        self.assertTrue(pg.evaluate("window.reviewWorkers[0].terminated===true"))
        self.assertFalse(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator("#zip-preview-button").click()
        pg.locator("#file-value").set_input_files({"name":"other.txt","mimeType":"text/plain","buffer":b"new"})
        self.assertTrue(pg.evaluate("window.reviewWorkers[1].terminated===true"))
        pg.evaluate("window.reviewWorkers[1].onmessage({data:{ok:true,inventory:{}}})")
        self.assertEqual(pg.locator(".zip-preview").count(),0)
        self.assertEqual(self.calls,["/api/session"])

    def test_support_preview_requires_explicit_confirmation_and_keeps_plain_text(self):
        pg=self.page
        submitted,preview_calls=[],[]
        limits={"available":True,"new_remaining":3,"followup_remaining":6,
                "new_limit":3,"followup_limit":6,"window_sec":86400,"max_text":1200}
        body="<img src=x onerror=alert(1)>\nMy message"
        def support(route,path):
            payload=route.request.post_data_json
            if path=="/api/support/list":
                route.fulfill(json={"items":[{"id":11,"status":"open","activity_at":1700000000,"answered":False}],
                                    "page":payload["page"],"more":False,"limits":limits})
            elif path=="/api/support/thread":
                route.fulfill(json={"ticket":{"id":payload["ticket_id"],"status":"open","created":1700000000,"waiting":False,"thread_count":2},
                                    "items":[{"kind":"initial","created":1700000000,"body":body},
                                             {"kind":"reply","created":1700000200,"body":"Answer <script>not executable</script>"}],
                                    "page":payload["page"],"more":False,"last_page":0})
            elif path=="/api/support/preview":
                preview_calls.append(payload)
                n=len(preview_calls)
                route.fulfill(json={"preview":dict(payload,body=payload["body"].strip(),
                                    nonce=str(n)*32,token="1234."+"a"*64,expires_in=600)})
            elif path=="/api/support/confirm":
                submitted.append(payload)
                if len(submitted)==1:
                    route.abort("connectionreset")
                else:
                    route.fulfill(json={"saved":True,"ticket_id":11,"entry_id":11,"duplicate":True})
            else:
                return False
            return True
        self.handler=support
        self.open()
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=support]").click()
        pg.wait_for_selector(".support-ticket")
        self.assertEqual(preview_calls,[])
        self.assertEqual(submitted,[])
        pg.locator(".support-ticket").click()
        pg.wait_for_selector(".support-bubble.reply")
        self.assertIn(body,pg.locator(".support-bubble").first.inner_text())
        self.assertEqual(pg.locator(".support-bubble img, .support-bubble script").count(),0)
        pg.locator("#support-followup").click()
        pg.locator("#support-body").fill(" "+body+" ")
        pg.locator("#support-preview").click()
        pg.wait_for_selector("#support-preview-view")
        self.assertEqual(pg.locator("#support-preview-body").text_content(),body)
        self.assertEqual(submitted,[])
        self.assertEqual(preview_calls[0],{"kind":"followup","ticket_id":11,"body":body})
        self.assertEqual(pg.locator("#support-preview-body img").count(),0)
        pg.locator("#support-edit").click()
        pg.locator("#support-body").fill("Revised "+body)
        pg.locator("#support-preview").click()
        pg.wait_for_selector("#support-preview-view")
        self.assertEqual(len(preview_calls),2)
        self.assertEqual(submitted,[])
        self.shot("support-preview-390")
        pg.locator("#support-confirm").click()
        pg.wait_for_selector("#support-check-list")
        self.assertEqual(len(submitted),1)
        self.assertTrue(pg.locator("#support-edit").is_disabled())
        pg.locator("#support-confirm").click()
        pg.wait_for_selector("#support-receipt-view")
        self.assertEqual(len(submitted),2)
        self.assertEqual(submitted[0],submitted[1])
        self.assertEqual(submitted[1]["nonce"],"2"*32)
        self.assertTrue(submitted[1]["confirm"])
        self.assertEqual(submitted[1]["body"],"Revised "+body)
        self.assertIn("не подтверждение",pg.locator("#support-receipt-text").inner_text())
        pg.locator("#support-receipt-list").click()
        pg.wait_for_selector(".support-ticket")
        self.assertEqual(pg.locator("#support-preview-body").text_content(),"")
        self.assertEqual(pg.locator("#support-body").input_value(),"")

    def test_support_guest_no_api_localized_errors_and_preview_expiry(self):
        pg=self.page
        self.open(signed=False)
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=support]").click()
        self.assertTrue(pg.locator("#support-new").is_disabled())
        self.assertTrue(pg.locator("#support-open-bot").is_enabled())
        self.assertEqual(self.calls,[])
        # Spanish verified session: the app-owned expiry error is translated;
        # user-provided request text is unchanged and no confirm is sent.
        def support(route,path):
            if path=="/api/session":
                route.fulfill(json=dict(SESSION,user=dict(SESSION["user"],lang="es")))
            elif path=="/api/support/list":
                route.fulfill(json={"items":[],"more":False,"page":0,"limits":{"available":True,"new_remaining":1,
                                    "followup_remaining":1,"new_limit":1,"followup_limit":1,"max_text":1200,"window_sec":86400}})
            elif path=="/api/support/preview":
                data=route.request.post_data_json
                route.fulfill(json={"preview":dict(data,nonce="n"*32,token="1234."+"b"*64,expires_in=1)})
            else:
                return False
            return True
        self.handler=support
        self.open("?support-fixture=1")
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=support]").click()
        pg.wait_for_function("!document.querySelector('#support-new').disabled")
        self.assertEqual(pg.locator("#support h1").inner_text(),"Soporte")
        pg.locator("#support-new").click()
        pg.locator("#support-body").fill("Texto del usuario: Ж")
        pg.locator("#support-preview").click()
        pg.wait_for_selector("#support-preview-view")
        self.assertIn("Ж",pg.locator("#support-preview-body").inner_text())
        pg.wait_for_function("document.querySelector('#support-expiry').textContent.includes('caducó')")
        self.assertTrue(pg.locator("#support-confirm").is_disabled())
        self.assertIn("caducó",pg.locator("#support-expiry").inner_text())
        self.assertNotIn("/api/support/confirm",self.calls)
        pg.locator(".mobile-nav [data-page=home]").click()
        self.assertEqual(pg.locator("#support-preview-body").text_content(),"")

    def test_in_app_legal_decision_without_forced_scroll_and_captcha_gate(self):
        import base64
        pg=self.page
        accepted=False
        loads=0
        decisions=[]
        image='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0yQAAAAASUVORK5CYII='
        def legal(route,path):
            nonlocal accepted,loads
            if path=="/api/session":
                route.fulfill(json=dict(SESSION,accepted=accepted,verified=False))
            elif path=="/api/legal/documents":
                loads+=1
                route.fulfill(json={"version":"2026-12-31.4","lang":"ru","accepted":accepted,"token":str(loads)*22,
                                    "copy":{"title":"Перед началом","terms":"Пользовательское соглашение","privacy":"Политика конфиденциальности",
                                            "accept":"Принимаю оба документа","decline":"Не принимаю","version":"Редакция"},
                                    "documents":{"terms":["Terms <img src=x onerror=alert(1)>","Page two"],
                                                 "privacy":["Privacy page"]}})
            elif path=="/api/legal/decision":
                payload=route.request.post_data_json;decisions.append(payload)
                accepted=payload["accepted"]
                route.fulfill(json={"accepted":accepted,"verified":False,"lang":"ru","version":"2026-12-31.4"})
            elif path=="/api/captcha/issue":
                route.fulfill(json={"challenge":"a"*16,"image":image})
            else:
                return False
            return True
        self.handler=legal
        self.open()
        pg.wait_for_function("!document.querySelector('#legal-accept').disabled")
        self.assertTrue(pg.locator("#legal-panel").is_visible())
        self.assertFalse(pg.locator("#captcha-panel").is_visible())
        self.assertEqual(decisions,[])
        pg.locator("#legal-terms").click()
        pg.wait_for_selector(".legal-document-page")
        self.assertEqual(pg.locator(".legal-document-page").count(),2)
        self.assertIn("<img",pg.locator(".legal-document-page").first.inner_text())
        self.assertEqual(pg.locator(".legal-document-page img").count(),0)
        pg.keyboard.press("Escape")
        self.assertEqual(decisions,[])
        pg.locator("#legal-decline").click()
        pg.wait_for_selector("#legal-reload")
        self.assertFalse(accepted)
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        self.assertEqual(decisions,[{"version":"2026-12-31.4","token":"1"*22,"accepted":False,"confirm":True}])
        pg.locator("#legal-reload").click()
        pg.wait_for_function("!document.querySelector('#legal-accept').disabled")
        pg.locator("#legal-accept").click()
        pg.wait_for_selector("#captcha-panel")
        pg.wait_for_selector("#captcha-picture")
        self.assertTrue(accepted)
        self.assertFalse(pg.locator("#legal-panel").is_visible())
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        self.assertEqual(decisions[-1],{"version":"2026-12-31.4","token":"2"*22,"accepted":True,"confirm":True})
        self.assertIn("/api/captcha/issue",self.calls)
        self.assertNotIn("/api/captcha/verify",self.calls)

    def test_review_filter_anonymized_text_preview_and_confirmation(self):
        pg=self.page
        previews,confirmed,filters=[],[],[]
        raw="<img src=x onerror=alert(1)> My genuine experience"
        saved=False
        def reviews(route,path):
            nonlocal saved
            payload=route.request.post_data_json
            if path=="/api/reviews/list":
                selected=payload["verified_only"];filters.append(selected)
                counts={"1":1,"2":0,"3":0,"4":1,"5":2 if selected else 3}
                rows=[{"rating":1,"text":"Negative verified review","verified":True},
                      {"rating":4,"text":raw,"verified":True}]
                if not selected:
                    rows.append({"rating":5,"text":"","verified":False})
                own={"rating":2,"body":"My edited description","text_state":"pending","verified":True,"text_displayed":False} if saved else None
                route.fulfill(json={"counts":counts,"total":sum(counts.values()),"items":rows,"page":0,"more":False,"own":own,"can_review":True})
            elif path=="/api/reviews/preview":
                previews.append(payload)
                route.fulfill(json={"preview":dict(payload,body=payload["body"].strip(),revision="",nonce="n"*32,token="1234."+"b"*64,expires_in=600)})
            elif path=="/api/reviews/confirm":
                confirmed.append(payload)
                saved=True
                route.fulfill(json={"saved":True,"already_current":False})
            else:
                return False
            return True
        self.handler=reviews
        self.open()
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=reviews]").click()
        pg.wait_for_selector(".review-card")
        self.assertEqual(filters,[True])
        self.assertIn("Negative verified review",pg.locator("#review-list").inner_text())
        self.assertIn(raw,pg.locator("#review-list").inner_text())
        self.assertEqual(pg.locator(".review-card img").count(),0)
        self.assertEqual(pg.locator(".review-card .verified").count(),2)
        pg.locator("#review-verified-only").uncheck()
        pg.wait_for_function("document.querySelectorAll('.review-card').length===3")
        self.assertEqual(filters,[True,False])
        self.assertIn("Нет подтверждения оплаты",pg.locator("#review-list").inner_text())
        pg.locator("#review-compose").click()
        self.assertTrue(pg.locator("#review-preview").is_disabled())
        pg.locator('[data-rating="2"]').click()
        pg.locator("#review-body").fill("My edited description")
        pg.locator("#review-preview").click()
        pg.wait_for_selector("#review-preview-view")
        self.assertEqual(confirmed,[])
        self.assertEqual(pg.locator("#review-preview-body").inner_text(),"My edited description")
        self.assertIn("ID аккаунта",pg.locator("#review-preview-view").inner_text())
        self.shot("review-preview-390")
        pg.locator("#review-confirm").click()
        pg.wait_for_selector("#review-done-view")
        self.assertEqual(len(confirmed),1)
        self.assertEqual(confirmed[0],{"rating":2,"body":"My edited description","revision":"","nonce":"n"*32,
                                       "token":"1234."+"b"*64,"confirm":True})
        pg.locator("#review-done-back").click()
        pg.wait_for_function("document.querySelector('#review-own').textContent.includes('ожидает модерации')")
        self.assertIn("Текст ожидает модерации",pg.locator("#review-own").inner_text())
        self.assertNotIn("Текст опубликован",pg.locator("#review-own").inner_text())
        self.assertEqual(previews,[{"rating":2,"body":"My edited description"}])

    def test_large_resume_verifies_real_prefix_without_second_start(self):
        import hashlib
        pg=self.page
        source=b"a"*(21*1024**2)
        chunk=8*1024**2
        offsets=[]
        interrupted=False
        def upload(route,path):
            nonlocal interrupted
            if path=="/api/file/large/start":
                route.fulfill(json={"token":"resume-fixture","chunk_size":chunk,"size":len(source)})
            elif path=="/api/file/large/chunk":
                offset=int(route.request.headers["x-upload-offset"])
                offsets.append(offset)
                if offset==chunk and not interrupted:
                    interrupted=True
                    route.fulfill(status=503,headers={"Retry-After":"60"},json={"error":"service_unavailable"})
                else:
                    route.fulfill(json={"received":min(offset+chunk,len(source))})
            elif path=="/api/file/large/status":
                self.assertEqual(route.request.post_data_json,{"token":"resume-fixture","name":"content.bin",
                                 "size":len(source),"mime":"application/octet-stream"})
                route.fulfill(json={"received":chunk,"chunk_size":chunk,"prefix_sha256":hashlib.sha256(source[:chunk]).hexdigest(),"seconds_left":600})
            elif path=="/api/file/large/finish":
                route.fulfill(json={"verdict":"unknown","title":"Проверка неполная","flags":[],"history":SESSION["history"],"account":SESSION["account"],
                                    "file":{"name":"content.bin","size":len(source),"sha256":hashlib.sha256(source).hexdigest(),
                                            "inspection":None,"scope":"hash_metadata"}})
            elif path=="/api/file/large/cancel":
                self.fail("successful resume must not cancel the job")
            else:
                return False
            return True
        self.handler=upload
        self.open("?tool=file")
        pg.set_default_timeout(25000)
        pg.locator("#file-value").set_input_files({"name":"content.bin","mimeType":"application/octet-stream","buffer":source})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#resume-upload")
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        self.assertEqual(self.calls.count("/api/file/large/start"),1)
        self.assertEqual(self.calls.count("/api/file/large/status"),0)
        pg.locator("#resume-upload").click()
        pg.wait_for_selector("#copy-current-report")
        self.assertEqual(self.calls.count("/api/file/large/start"),1)
        self.assertEqual(self.calls.count("/api/file/large/status"),1)
        self.assertEqual(self.calls.count("/api/file/large/finish"),1)
        self.assertEqual(offsets,[0,chunk,chunk,2*chunk])
        self.assertEqual(pg.locator("#resume-upload").count(),0)

    def test_large_resume_mismatch_and_changed_selection_cancel_job(self):
        pg=self.page
        chunk=4*1024**2
        source=b"b"*(21*1024**2)
        phase=0
        offsets=[]
        def upload(route,path):
            nonlocal phase
            if path=="/api/file/large/start":
                phase+=1
                route.fulfill(json={"token":"fixture-"+str(phase),"chunk_size":chunk,"size":len(source)})
            elif path=="/api/file/large/chunk":
                offset=int(route.request.headers["x-upload-offset"]);offsets.append((phase,offset))
                if offset==0:
                    route.fulfill(json={"received":chunk})
                else:
                    route.fulfill(status=503,headers={"Retry-After":"60"},json={"error":"service_unavailable"})
            elif path=="/api/file/large/status":
                route.fulfill(json={"received":chunk,"chunk_size":chunk,"prefix_sha256":"0"*64,"seconds_left":600})
            elif path=="/api/file/large/cancel":
                route.fulfill(json={"cancelled":True})
            else:
                return False
            return True
        self.handler=upload
        self.open("?tool=file")
        pg.set_default_timeout(25000)
        pg.locator("#file-value").set_input_files({"name":"original.bin","mimeType":"application/octet-stream","buffer":source})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#resume-upload")
        pg.locator("#resume-upload").click()
        pg.wait_for_function("document.querySelector('#result').textContent.includes('не совпадает')")
        pg.wait_for_function("!document.querySelector('#scanform button[type=submit]').disabled")
        self.assertEqual(offsets,[(1,0),(1,chunk)])
        self.assertEqual(self.calls.count("/api/file/large/cancel"),1)
        self.assertNotIn("/api/file/large/finish",self.calls)
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#resume-upload")
        pg.locator("#file-value").set_input_files({"name":"different.txt","mimeType":"text/plain","buffer":b"new"})
        pg.wait_for_function("!document.querySelector('#scanform button[type=submit]').disabled")
        self.assertEqual(self.calls.count("/api/file/large/cancel"),2)
        self.assertEqual(pg.locator("#resume-upload").count(),0)

    def test_close_ticket_and_delete_review_require_distinct_confirmation(self):
        pg=self.page
        closed=False
        deleted=False
        changes=[]
        limits={"available":True,"new_remaining":3,"followup_remaining":6,
                "new_limit":3,"followup_limit":6,"window_sec":86400,"max_text":1200}
        def handler(route,path):
            nonlocal closed,deleted
            if path=="/api/support/list":
                route.fulfill(json={"items":[{"id":11,"status":"closed" if closed else "open",
                                            "activity_at":1700000000,"answered":False}],
                                    "page":0,"more":False,"limits":limits})
            elif path=="/api/support/thread":
                route.fulfill(json={"ticket":{"id":11,"status":"closed" if closed else "open",
                                            "created":1700000000,"waiting":False,"thread_count":1},
                                    "items":[{"kind":"initial","created":1700000000,"body":"My request"}],
                                    "page":0,"more":False,"last_page":0})
            elif path=="/api/support/close/preview":
                route.fulfill(json={"preview":{"ticket_id":11,"nonce":"a"*32,"token":"1234."+"b"*64,"expires_in":600}})
            elif path=="/api/support/close/confirm":
                changes.append((path,route.request.post_data_json));closed=True
                route.fulfill(json={"closed":True,"already_closed":False})
            elif path=="/api/reviews/list":
                own=None if deleted else {"rating":4,"body":"My review","text_state":"pending","verified":True,"text_displayed":False}
                route.fulfill(json={"counts":{"1":0,"2":0,"3":0,"4":0 if deleted else 1,"5":0},
                                    "total":0 if deleted else 1,"items":[] if deleted else [{"rating":4,"text":"","verified":True}],
                                    "page":0,"more":False,"own":own,"can_review":True})
            elif path=="/api/reviews/delete/preview":
                route.fulfill(json={"preview":{"rating":4,"revision":"revision1","nonce":"c"*32,"token":"1234."+"d"*64,"expires_in":600}})
            elif path=="/api/reviews/delete/confirm":
                changes.append((path,route.request.post_data_json));deleted=True
                route.fulfill(json={"deleted":True,"already_absent":False})
            else:
                return False
            return True
        self.handler=handler
        self.open()
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=support]").click()
        pg.locator(".support-ticket").click()
        pg.wait_for_selector(".support-bubble")
        pg.locator("#support-close").click()
        pg.wait_for_selector("#modal.open")
        self.assertEqual(changes,[])
        self.assertTrue(pg.locator("#modal .close").evaluate("n=>n===document.activeElement"))
        pg.keyboard.press("Escape")
        self.assertFalse(closed)
        pg.locator("#support-close").click()
        pg.wait_for_selector("#modal.open")
        pg.locator("#modal-ok").click()
        pg.wait_for_function("document.querySelector('#support-thread-meta').textContent.includes('Закрыто')")
        self.assertTrue(closed)
        self.assertTrue(pg.locator("#support-followup").is_disabled())
        self.assertIn("My request",pg.locator("#support-thread").inner_text())
        self.assertEqual(changes[0],("/api/support/close/confirm",{"ticket_id":11,"nonce":"a"*32,"token":"1234."+"b"*64,"confirm":True}))
        pg.locator(".mobile-nav [data-page=help]").click()
        pg.locator("#help [data-page=reviews]").click()
        pg.wait_for_selector("#review-delete")
        pg.locator("#review-delete").click()
        pg.wait_for_selector("#modal.open")
        self.assertFalse(deleted)
        self.assertTrue(pg.locator("#modal .close").evaluate("n=>n===document.activeElement"))
        pg.keyboard.press("Escape")
        self.assertFalse(deleted)
        pg.locator("#review-delete").click()
        pg.wait_for_selector("#modal.open")
        pg.locator("#modal-ok").click()
        pg.wait_for_function("document.querySelector('#review-delete').hidden")
        self.assertTrue(deleted)
        self.assertEqual(changes[1],("/api/reviews/delete/confirm",{"revision":"revision1","nonce":"c"*32,"token":"1234."+"d"*64,"confirm":True}))

    def test_exact_history_type_and_period_report_download(self):
        from datetime import date,timedelta
        records=[{"target":"old ambiguous","verdict":"unknown","created":1700000000},
                 {"target":"domain.test","verdict":"warning","created":1700000001,"type":"link"},
                 {"target":"file.zip","verdict":"safe","created":1700000002,"type":"file"},
                 {"target":"QR","verdict":"warning","created":1700000003,"type":"qr"}]
        requests=[]
        def typed(route,path):
            if path=="/api/session":
                route.fulfill(json=dict(SESSION,history=records))
            elif path=="/api/history/activity":
                days=route.request.post_data_json["days"];start=date(2026,12,31)-timedelta(days=days-1)
                daily={(start+timedelta(days=i)).isoformat():0 for i in range(days)}
                daily["2026-12-31"]=4
                route.fulfill(json={"activity":{"start":start.isoformat(),"end":"2026-12-31","days":days,"daily":daily,
                                    "totals":{"safe":1,"warning":2,"danger":0,"unknown":1},
                                    "kind_totals":{"link":1,"file":1,"qr":1,"unknown":1}}})
            elif path=="/api/history/activity/report":
                days=route.request.post_data_json["days"];requests.append(days)
                route.fulfill(json={"filename":"antiscam-activity-"+str(days)+"d.txt","text":"UTC aggregate: 4 checks"})
            else:
                return False
            return True
        self.handler=typed
        self.open()
        pg=self.page
        pg.locator("#home-history [data-page=history]").click()
        pg.locator("#history-type").select_option("unknown")
        self.assertEqual(pg.locator("#all-history .history-row strong").all_text_contents(),["old ambiguous"])
        self.assertIn("Тип не установлен",pg.locator("#all-history .history-row small").inner_text())
        pg.locator("#history-type").select_option("qr")
        self.assertEqual(pg.locator("#all-history .history-row strong").all_text_contents(),["QR"])
        pg.locator("#history-filter").select_option("safe")
        self.assertEqual(pg.locator("#all-history .history-row").count(),0)
        pg.locator("#activity-panel > summary").click()
        pg.wait_for_selector(".activity-kinds")
        self.assertIn("Тип не установлен: 1",pg.locator(".activity-kinds").inner_text())
        self.assertEqual(requests,[])
        pg.locator('[data-period="30"]').click()
        pg.wait_for_function("document.querySelectorAll('.activity-bar').length===30")
        pg.locator("#activity-download").click()
        pg.wait_for_selector("#modal.open .export-preview")
        self.assertEqual(requests,[30])
        self.assertEqual(pg.locator(".export-preview").input_value(),"UTC aggregate: 4 checks")
        with pg.expect_download() as downloaded:
            pg.locator("#modal-ok").click()
        self.assertEqual(downloaded.value.suggested_filename,"antiscam-activity-30d.txt")

    def test_current_summary_download_is_explicit_and_sanitized(self):
        self.open("?tool=file")
        pg=self.page
        pg.locator("#file-value").set_input_files({"name":"note.txt","mimeType":"text/plain","buffer":b"hello!"})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#save-current-report")
        pg.locator("#save-current-report").click()
        pg.wait_for_selector("#modal.open .export-preview")
        report=pg.locator(".export-preview").input_value()
        self.assertIn("SHA-256: "+"a"*64,report)
        self.assertNotIn("note.txt",report)
        with pg.expect_download() as downloaded:
            pg.locator("#modal-ok").click()
        self.assertEqual(downloaded.value.suggested_filename,"antiscam-current-report.txt")
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"report.txt"
            downloaded.value.save_as(target)
            self.assertEqual(target.read_text(),report)
        self.assertEqual(self.calls,["/api/session","/api/upload"])

    def test_local_integrity_comparison_uses_real_hash_worker_and_no_api(self):
        import hashlib
        pg=self.page
        data=b"benign local fixture"
        self.open("?tool=file")
        pg.locator("#file-value").set_input_files({"name":"local.txt","mimeType":"text/plain","buffer":data})
        pg.locator(".integrity-preview summary").click()
        pg.locator("#integrity-input").fill("not-a-hash")
        self.assertTrue(pg.locator("#integrity-compare").is_disabled())
        pg.locator("#integrity-input").fill(hashlib.sha256(data).hexdigest().upper())
        pg.locator("#integrity-compare").click()
        pg.wait_for_function("document.querySelector('#integrity-result').textContent.includes('Отпечатки совпадают')")
        self.assertIn("не гарантия безопасности",pg.locator("#integrity-result").inner_text())
        self.assertEqual(pg.locator("#integrity-result .file-hash").inner_text(),hashlib.sha256(data).hexdigest())
        self.assertEqual(self.calls,["/api/session"])
        pg.locator("#integrity-input").fill("0"*64)
        pg.locator("#integrity-compare").click()
        pg.wait_for_function("document.querySelector('#integrity-result').textContent.includes('Отпечатки не совпадают')")
        self.assertEqual(self.calls,["/api/session"])
        self.assertFalse(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator("#tab-link").click()
        self.assertEqual(pg.locator(".integrity-preview").count(),0)

    def test_safety_guide_signed_unverified_lazy_load_and_cleanup(self):
        pg=self.page
        topics=("link","account","payment","device")
        steps=lambda n:[{"title":f"Шаг {i+1}","detail":"Plain guidance"} for i in range(n)]
        guide={"triage":{"title":"Куда обратиться","body":"Choose a category",
                         "choices":[{"id":topic,"label":topic} for topic in (*topics,"unsure")],
                         "unsure":{"title":"Не уверен","body":"Start here","order":["payment","device","account","link"]}},
               "plans":{topic:{"title":topic,"urgent":"Do not open suspicious files","steps":steps(4)} for topic in topics},
               "checkup":{"title":"Настройки","intro":"Check manually","steps":steps(6),"done":"Done"},
               "articles":{kind:{"title":kind,"body":"Example advice"} for kind in ("results","files","evidence","data")},
               "labels":{"now":"Сейчас","followup":"Затем","progress":"Прогресс","incident_done":"Готово","reset":"Сбросить","back":"Назад"}}
        def handler(route,path):
            if path=="/api/session":
                route.fulfill(json=dict(SESSION,verified=False))
            elif path=="/api/captcha/issue":
                route.fulfill(status=429,json={"error":"captcha_wait","message":"Подожди"})
            elif path=="/api/safety/guide":
                self.assertEqual(route.request.post_data_json,{"lang":"ru"})
                route.fulfill(json={"lang":"ru","guide":guide})
            else:
                return False
            return True
        self.handler=handler
        self.open()
        pg.locator(".mobile-nav [data-page=safety]").click()
        self.assertNotIn("/api/safety/guide",self.calls)
        pg.wait_for_function("!document.querySelector('#safety-guide-load').disabled")
        pg.locator("#safety-guide-load").click()
        pg.wait_for_selector("#safety-guide-body .safety-guide .sg-tab")
        self.assertEqual(self.calls.count("/api/safety/guide"),1)
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator(".mobile-nav [data-page=home]").click()
        self.assertEqual(pg.locator("#safety-guide-body .safety-guide").count(),0)
        pg.locator(".mobile-nav [data-page=safety]").click()
        self.assertEqual(pg.locator("#safety-guide-body .safety-guide").count(),0)
        pg.locator("#safety-guide-load").click()
        pg.wait_for_selector("#safety-guide-body .safety-guide .sg-tab")
        self.assertEqual(self.calls.count("/api/safety/guide"),2)
        pg.locator("#safety-guide-load").click()
        self.assertEqual(pg.locator("#safety-guide-body .safety-guide").count(),0)

    def test_successful_http_without_valid_scan_response_is_not_a_check_result(self):
        pg=self.page
        attempt=0
        def malformed(route,path):
            nonlocal attempt
            if path=="/api/check":
                attempt+=1
                if attempt==1:
                    route.fulfill(status=200,content_type="text/html",body="<html>temporary proxy page</html>")
                else:
                    route.fulfill(json={"verdict":"unknown","title":"","flags":[]})
                return True
            if path=="/api/upload":
                route.fulfill(json=["not", "an", "object"])
                return True
            return False
        self.handler=malformed
        self.open()
        pg.locator("#value").fill("https://example.test")
        for _ in range(2):
            pg.locator("#scanform [type=submit]").click()
            pg.wait_for_function("document.querySelector('#result').textContent.includes('Сервер не подтвердил ответ')")
            self.assertIn("Проверка не выполнена",pg.locator("#result").inner_text())
            self.assertNotIn("Явных признаков",pg.locator("#result").inner_text())
            self.assertEqual(pg.locator("#copy-current-report").count(),0)
            pg.wait_for_function("!document.querySelector('#scanform button[type=submit]').disabled")
        pg.locator("#tab-file").click()
        pg.locator("#file-value").set_input_files({"name":"note.txt","mimeType":"text/plain","buffer":b"hello!"})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_function("document.querySelector('#result').textContent.includes('Сервер не подтвердил ответ')")
        self.assertEqual(pg.locator("#copy-current-report").count(),0)
        self.assertEqual(pg.locator("#save-current-report").count(),0)

    def test_malformed_finish_response_preserves_same_job_for_status_check(self):
        pg=self.page
        chunk=8*1024**2
        size=21*1024**2
        def malformed_finish(route,path):
            if path=="/api/file/large/start":
                route.fulfill(json={"token":"known-job","chunk_size":chunk,"size":size})
            elif path=="/api/file/large/chunk":
                offset=int(route.request.headers["x-upload-offset"])
                route.fulfill(json={"received":min(offset+chunk,size)})
            elif path=="/api/file/large/finish":
                route.fulfill(status=200,content_type="text/plain",body="unconfirmed")
            elif path=="/api/file/large/status":
                route.fulfill(status=404,json={"error":"upload_expired","message":"Загрузка не найдена или устарела."})
            elif path=="/api/file/large/cancel":
                route.fulfill(status=404,json={"error":"upload_expired"})
            else:
                return False
            return True
        self.handler=malformed_finish
        self.open("?tool=file")
        pg.set_default_timeout(25000)
        pg.locator("#file-value").set_input_files({"name":"file.bin","mimeType":"application/octet-stream","buffer":b"x"*size})
        pg.locator("#scanform [type=submit]").click()
        pg.wait_for_selector("#resume-upload")
        self.assertNotIn("Результат проверки",pg.locator("#result").inner_text())
        self.assertEqual(pg.locator("#copy-current-report").count(),0)
        self.assertEqual(self.calls.count("/api/file/large/start"),1)
        pg.locator("#resume-upload").click()
        pg.wait_for_function("document.querySelector('#result').textContent.includes('Проверь историю')")
        self.assertEqual(self.calls.count("/api/file/large/status"),1)
        self.assertEqual(self.calls.count("/api/file/large/start"),1)
        self.assertEqual(self.calls.count("/api/file/large/finish"),1)
        self.assertEqual(pg.locator("#copy-current-report").count(),0)

    def test_receipts_link_is_exact_and_requires_verified_session(self):
        pg=self.page
        self.open(signed=False)
        pg.locator(".mobile-nav [data-page=account]").click()
        self.assertTrue(pg.locator("#account-receipts").is_disabled())
        self.assertEqual(self.calls,[])
        self.open("?receipt-fixture=1")
        pg.evaluate("""() => {
            window.Telegram={WebApp:{initData:'offline-fixture',platform:'android',
              openTelegramLink:(url)=>{window.receiptLink=url}}};
            tg=window.Telegram.WebApp;
        }""")
        pg.locator(".mobile-nav [data-page=account]").click()
        pg.locator("#account-receipts").click()
        url=pg.evaluate("window.receiptLink")
        self.assertTrue(url.startswith("https://t.me/"))
        self.assertTrue(url.endswith("?start=web_receipts"))
        self.assertEqual(self.calls,["/api/session"])

    def test_malformed_session_cannot_unlock_scans_or_account_actions(self):
        def malformed(route,path):
            if path!="/api/session":
                return False
            route.fulfill(json=dict(SESSION,accepted="false",verified="true"))
            return True
        self.handler=malformed
        pg=self.page
        pg.goto(APP+"/"+SIGNED_FIXTURE)
        pg.wait_for_function("document.querySelector('#session-pill').textContent==='НЕТ ВХОДА'")
        self.assertTrue(pg.locator("#scanform [type=submit]").is_disabled())
        pg.locator(".mobile-nav [data-page=account]").click()
        self.assertTrue(pg.locator("#account-receipts").is_disabled())
        self.assertTrue(pg.locator("#buy").is_disabled())
        self.assertEqual(self.calls,["/api/session"])
