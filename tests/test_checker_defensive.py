"""Offline checker regressions: no submitted host or real service is contacted."""

import hashlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from PIL import Image

import checker
import extras


def codes(result):
    return {flag.code for flag in result.flags}


def file_codes(result):
    return {code for _, code, _ in result.flags}


def message_file(name, mime="", size=5):
    return SimpleNamespace(document=SimpleNamespace(file_name=name, mime_type=mime, file_size=size, file_id="fixture-only"))


class StaticURLTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        checker._cache.clear()
        self.addCleanup(checker._cache.clear)

    async def test_shorteners_and_private_or_malformed_addresses_never_contact_providers(self):
        with patch.object(checker, "_domain_reputation", AsyncMock()) as lookup:
            for url, expected in (
                ("not a link", "invalid_url"),
                ("https://", "invalid_url"),
                ("http://[2001:db8::1]/", "private_address"),
                ("https://192.0.2.1/", "private_address"),
                ("https://sample.local/", "invalid_url"),
                ("https://bit.ly/fixture", "shortener"),
            ):
                with self.subTest(url=url):
                    result = await checker.analyze_url(url)
                    self.assertIn(expected, codes(result))
                    self.assertIn("check_incomplete", codes(result))
            lookup.assert_not_awaited()

    async def test_sensitive_url_and_invite_do_not_leave_checker(self):
        with patch.object(checker, "_domain_reputation", AsyncMock()) as lookup:
            for url, expected in (
                ("https://example.com/?example=fixture", "sensitive_url"),
                ("https://example.com/#fixture", "sensitive_url"),
                ("https://example.com/reset-password/fixture", "sensitive_url"),
                ("https://t.me/+fixture", "tme_invite"),
                ("https://example.com@other.example.com/", "userinfo"),
            ):
                with self.subTest(url=url):
                    result = await checker.analyze_url(url)
                    self.assertIn(expected, codes(result))
                    self.assertIn("check_incomplete", codes(result))
                    self.assertFalse(any(flag.level == "ok" for flag in result.flags))
                    self.assertNotIn("fixture", result.url)
                    self.assertEqual(result.url, result.final_url)
            lookup.assert_not_awaited()

    async def test_visibility_indicators_never_normalize_into_network_targets(self):
        with patch.object(checker, "_domain_reputation", AsyncMock()) as lookup:
            url = "https://exam\u200bple.com/synthetic"
            result = await checker.analyze_url(url)
            self.assertIn("url_visibility", codes(result))
            self.assertIn("invalid_url", codes(result))
            self.assertIn("[U+200B]", checker.escape(url))
            lookup.assert_not_awaited()

    async def test_familiar_domain_content_remains_unverified(self):
        with patch.object(checker, "_domain_reputation", AsyncMock(return_value={})):
            result = await checker.analyze_url("https://t.me/example_channel")
        self.assertTrue(result.official)
        self.assertIn("official_content", codes(result))
        self.assertIn("check_incomplete", codes(result))
        self.assertEqual(result.risk_level, "unknown")
        self.assertFalse(any(flag.level == "critical" for flag in result.flags))

    async def test_legitimate_single_script_idn_is_not_called_malicious(self):
        with patch.object(checker, "_domain_reputation", AsyncMock(return_value={})):
            result = await checker.analyze_url("https://пример.рф")
        self.assertIn("punycode", codes(result))
        self.assertNotIn("mixed_script", codes(result))
        self.assertFalse(any(flag.level == "critical" for flag in result.flags))
        self.assertIn("check_incomplete", codes(result))

    async def test_no_result_or_provider_error_cannot_produce_clean_verdict(self):
        with patch.object(checker, "_domain_reputation", AsyncMock(side_effect=RuntimeError("fixture outage"))):
            result = await checker.analyze_url("https://example.com")
        self.assertIn("check_incomplete", codes(result))
        self.assertEqual(result.reputation, {})
        self.assertEqual(result.risk_score, 0)

    async def test_provider_requests_carry_only_registered_domain_no_arbitrary_destinations(self):
        calls = []
        original_client = httpx.AsyncClient

        def responder(request):
            calls.append(request)
            host = request.url.host
            if host == "rdap.org":
                return httpx.Response(200, json={"events": []})
            if host == "urlhaus-api.abuse.ch":
                return httpx.Response(200, json={"query_status": "no_results"})
            if host == "urlscan.io":
                return httpx.Response(200, json={"results": [{"verdicts": {"overall": {"malicious": False}}}]})
            if host == "safebrowsing.googleapis.com":
                return httpx.Response(200, json={})
            if host == "www.virustotal.com":
                return httpx.Response(200, json={"data": {"attributes": {"last_analysis_stats": {"harmless": 12}}}})
            self.fail(f"Unexpected destination: {host}")

        def factory(*args, **kwargs):
            self.assertIs(kwargs.get("follow_redirects"), False)
            return original_client(*args, transport=httpx.MockTransport(responder), **kwargs)

        with patch.object(checker.httpx, "AsyncClient", side_effect=factory):
            result = await checker.analyze_url("https://personal.example.com/public-fixture-path", "fake-sb-key", "fake-vt-key")
        self.assertEqual(len(calls), 5)
        for request in calls:
            serialized = str(request.url) + request.content.decode(errors="replace")
            self.assertNotIn("personal.example.com", serialized)
            self.assertNotIn("public-fixture-path", serialized)
            self.assertNotIn("https://personal.", serialized)
        self.assertIn("check_incomplete", codes(result))
        self.assertIsNone(result.ssl_valid)
        self.assertIsNone(result.ip)
        self.assertFalse(result.page["reachable"])
        self.assertEqual(result.reputation["virustotal"], {"harmless": 12})
        self.assertEqual(len(checker._cache), 1)
        self.assertNotIn("public-fixture-path", repr(checker._cache))
        self.assertEqual(result.url, "personal.example.com")
        self.assertEqual(result.final_url, result.url)

    async def test_provider_redirect_to_any_target_is_not_followed(self):
        original_client = httpx.AsyncClient
        requests = []
        def responder(request):
            requests.append(request.url.host)
            return httpx.Response(302, headers={"Location": "https://example.com/fixture"})
        def factory(*args, **kwargs):
            return original_client(*args, transport=httpx.MockTransport(responder), **kwargs)
        with patch.object(checker.httpx, "AsyncClient", side_effect=factory):
            result = await checker.analyze_url("https://example.com/")
        self.assertEqual(set(requests), {"urlscan.io", "urlhaus-api.abuse.ch", "rdap.org"})
        self.assertNotIn("example.com", requests)
        self.assertIn("check_incomplete", codes(result))
        self.assertEqual(result.reputation, {})

    def test_extract_bare_public_domains_not_emails_or_versions(self):
        result = checker.extract_urls("Contact mail@example.com; release 1.2.3; see example.com/path or https://example.net")
        self.assertEqual(result, ["https://example.com/path", "https://example.net"])
        self.assertEqual(checker.extract_urls("exam\u200bple.com"), [])

    async def test_positive_passive_evidence_can_raise_risk_but_scope_is_still_incomplete(self):
        with patch.object(checker, "_domain_reputation", AsyncMock(return_value={"urlhaus": {"listed": True}})):
            result = await checker.analyze_url("https://example.com/")
        self.assertTrue(any(f.code == "urlhaus" and f.level == "critical" for f in result.flags))
        self.assertIn("check_incomplete", codes(result))


class FileTriageTests(unittest.IsolatedAsyncioTestCase):
    async def test_metadata_only_without_key_never_downloads(self):
        bot = SimpleNamespace(download=AsyncMock())
        result = await checker.check_file(bot, message_file("photo.png", "image/png"))
        bot.download.assert_not_awaited()
        self.assertIn("file_unverified", file_codes(result))
        self.assertFalse(result.downloaded)
        self.assertEqual(result.sha256, "")
        self.assertEqual(result.risk_score, 0)

    async def test_disguised_executable_metadata_and_active_documents(self):
        bot = SimpleNamespace(download=AsyncMock())
        for name, mime, expected in (
            ("fixture.txt.exe", "text/plain", {"bad_ext", "double_ext"}),
            ("fixture.exe ", "application/octet-stream", {"bad_ext", "file_visibility"}),
            ("fixture.pdf", "image/png", {"active_document", "mime_mismatch"}),
            ("fixture.tar.gz", "application/gzip", {"archive"}),
            ("fixture.svg", "image/svg+xml", {"active_document"}),
        ):
            with self.subTest(name=name):
                result = await checker.check_file(bot, message_file(name, mime))
                self.assertTrue(expected <= file_codes(result))
                self.assertIn("file_unverified", file_codes(result))
                if name.endswith(".tar.gz"):
                    self.assertNotIn("double_ext", file_codes(result))
        bot.download.assert_not_awaited()

    async def test_configured_hash_lookup_submits_only_hash(self):
        data = b"benign offline fixture"
        async def download(_file_id, *, destination):
            destination.write(data)
        bot = SimpleNamespace(download=AsyncMock(side_effect=download))
        expected_hash = hashlib.sha256(data).hexdigest()
        original_client = httpx.AsyncClient
        requests = []
        def responder(request):
            requests.append(request)
            return httpx.Response(200, json={"data": {"attributes": {"last_analysis_stats": {"malicious": 0, "harmless": 12}}}})
        def factory(*args, **kwargs):
            return original_client(*args, transport=httpx.MockTransport(responder), **kwargs)
        with patch.object(checker.httpx, "AsyncClient", side_effect=factory):
            result = await checker.check_file(bot, message_file("fixture.txt", "text/plain", len(data)), "fake-vt-key")
        self.assertTrue(result.downloaded)
        self.assertEqual(result.sha256, expected_hash)
        self.assertEqual(len(requests), 1)
        self.assertEqual(str(requests[0].url), f"https://www.virustotal.com/api/v3/files/{expected_hash}")
        self.assertEqual(requests[0].method, "GET")
        self.assertEqual(requests[0].content, b"")
        self.assertIn("vt_clean", file_codes(result))
        self.assertIn("file_unverified", file_codes(result))

    async def test_actual_download_size_is_bounded_even_if_metadata_understates_size(self):
        async def download(_file_id, *, destination):
            destination.write(b"12345")
        bot = SimpleNamespace(download=AsyncMock(side_effect=download))
        with patch.object(checker, "MAX_DOWNLOAD", 4), patch.object(checker, "_vt_hash", AsyncMock()) as lookup:
            result = await checker.check_file(bot, message_file("fixture.txt", "text/plain", 2), "fake-vt-key")
        self.assertFalse(result.downloaded)
        self.assertEqual(result.sha256, "")
        self.assertIn("download_fail", file_codes(result))
        lookup.assert_not_awaited()

    async def test_advertised_large_file_is_not_downloaded(self):
        bot = SimpleNamespace(download=AsyncMock())
        result = await checker.check_file(bot, message_file("fixture.txt", "text/plain", checker.MAX_DOWNLOAD + 1), "fake-vt-key")
        bot.download.assert_not_awaited()
        self.assertIn("too_big", file_codes(result))
        self.assertIn("file_unverified", file_codes(result))


class SocialAndQRTests(unittest.TestCase):
    def test_social_engineering_patterns_multilingual(self):
        examples = (
            ("Пришли код подтверждения из SMS", "code_request"),
            ("Send your recovery phrase", "credential_request"),
            ("Надішли пароль", "credential_request"),
            ("Envía el código de verificación", "code_request"),
            ("Оплати комиссию чтобы получить выигрыш", "fee_prize"),
            ("Срочно, аккаунт будет заблокирован", "urgency"),
            ("Install remote access software", "remote_access"),
            ("Share your screen", "remote_access"),
            ("Проголосуй: example.com/vote", "vote"),
            ("guaranteed profit", "invest"),
        )
        for fixture, want in examples:
            with self.subTest(fixture=fixture):
                self.assertIn(want, extras.scam_signs(fixture))

    def test_neutral_text_and_clear_negative_instruction_do_not_warn(self):
        for fixture in ("Hello, see you tomorrow", "Never share your verification code", "Никогда не сообщи код подтверждения", "👩\u200d💻 Working on a project"):
            self.assertEqual(extras.scam_signs(fixture), [])

    def test_invisible_character_inside_word_is_detected(self):
        self.assertIn("visibility", extras.scam_signs("exam\u200bple"))
        self.assertIn("visibility", extras.scam_signs("visible\u202e"))

    def test_qr_decoding_is_bounded_and_local(self):
        out = io.BytesIO()
        Image.new("RGB", (2, 2), "white").save(out, format="PNG")
        with patch.object(extras.zxingcpp, "read_barcodes", return_value=[SimpleNamespace(text="offline fixture")]) as decode:
            self.assertEqual(extras.read_qr(out.getvalue()), ["offline fixture"])
            decode.assert_called_once()
        with patch.object(extras, "MAX_QR_PIXELS", 1), patch.object(extras.zxingcpp, "read_barcodes", Mock()) as decode:
            self.assertEqual(extras.read_qr(out.getvalue()), [])
            decode.assert_not_called()
