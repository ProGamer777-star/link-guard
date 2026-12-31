"""Offline synthetic fixtures: no executable code, no external services."""
import bz2
import gzip
import io
import lzma
import tarfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import archive_scan
import checker
import file_context
import main
from aiogram.enums import ChatType


def zipped(entries):
    with io.BytesIO() as data:
        with zipfile.ZipFile(data, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for name, value in entries:
                z.writestr(name, value)
        return data.getvalue()


def tarred(entries):
    with io.BytesIO() as data:
        with tarfile.open(fileobj=data, mode='w') as t:
            for name, value in entries:
                info = tarfile.TarInfo(name)
                info.size = len(value)
                t.addfile(info, io.BytesIO(value))
        return data.getvalue()


def check(data, name):
    return archive_scan.scan(data, name, classify=checker._classify_member)


class StaticArchiveTests(unittest.TestCase):
    def test_clean_nested_zip_reads_every_leaf(self):
        payload = zipped([('notes.txt', b'hello'), ('nested.zip', zipped([('data.csv', b'x,y\n1,2')]))])
        report = check(payload, 'sample.zip')
        self.assertTrue(report.complete)
        self.assertEqual((report.archives, report.files, report.finding_count), (2, 2, 0))
        self.assertEqual({name for name, _ in report.reviewed}, {'sample.zip!/notes.txt', 'sample.zip!/nested.zip!/data.csv'})

    def test_compressed_tar_and_single_member(self):
        data = tarred([('readme.txt', b'hello'), ('data.csv', b'1,2')])
        for name, wrapped in [('a.tar', data), ('a.tar.gz', gzip.compress(data)), ('a.tar.bz2', bz2.compress(data)), ('a.tar.xz', lzma.compress(data))]:
            with self.subTest(name=name):
                report = check(wrapped, name)
                self.assertTrue(report.complete, report.issues)
                self.assertEqual(report.files, 2)
        report = check(gzip.compress(b'plain text'), 'note.txt.gz')
        self.assertTrue(report.complete)
        self.assertEqual(report.files, 1)

    def test_nested_risky_name_and_test_signature(self):
        fixture = b'X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'
        report = check(zipped([('nested.zip', zipped([('test.txt', fixture), ('photo.png.exe', b'inert placeholder')]))]), 'bundle.zip')
        self.assertTrue(report.complete)
        self.assertIn(('double_ext', 'bundle.zip!/nested.zip!/photo.png.exe'), report.findings)
        self.assertIn(('test_signature', 'bundle.zip!/nested.zip!/test.txt'), report.findings)

    def test_unsupported_corrupt_and_excess_entries_not_clean(self):
        for name, data, issue in [('x.rar', b'Rar!\x1a\x07', 'archive_unreadable'), ('broken.zip', b'PK\x03\x04', 'archive_unreadable')]:
            with self.subTest(name=name):
                report = check(data, name)
                self.assertFalse(report.complete)
                self.assertIn(issue, report.issues)
        with patch.object(archive_scan, 'MAX_ENTRIES', 1):
            report = check(zipped([('a.txt', b'a'), ('b.txt', b'b')]), 'bundle.zip')
        self.assertIn('scan_limit', report.issues)
        with patch.object(archive_scan, 'MAX_EXPANDED', 5):
            report = check(zipped([('a.txt', b'abcdef')]), 'bundle.zip')
        self.assertIn('scan_limit', report.issues)
        self.assertFalse(report.complete)

    def test_7zip_real_decoder_and_worker(self):
        import ctypes, libarchive
        buf = ctypes.create_string_buffer(1024*1024)
        with libarchive.memory_writer(buf, '7zip') as output:
            output.add_file_from_memory('note.txt', 5, b'hello')
            output.add_file_from_memory('data.csv', 3, b'a,b')
        result = checker.FileResult(name='sample.7z')
        checker.inspect_file_bytes(result, buf.raw)
        report = result.inspection
        self.assertTrue(report.complete, report.issues)
        self.assertEqual(report.files, 2)
        self.assertFalse(report.findings)

    def test_special_objects_not_extracted(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as f:
            symlink = tarfile.TarInfo('shortcut')
            symlink.type = tarfile.SYMTYPE
            symlink.linkname = 'elsewhere.txt'
            f.addfile(symlink)
        report = check(data.getvalue(), 'fixture.tar')
        self.assertFalse(report.complete)
        self.assertIn('archive_link', report.finding_codes)

    def test_signature_mismatch_and_findings_cap(self):
        self.assertIn('content_mismatch', check(b'plain text', 'photo.jpg').finding_codes)
        with patch.object(archive_scan, 'MAX_FINDINGS', 1):
            r = check(zipped([('a.exe',b'no code'), ('b.txt.exe', b'no code')]), 'a.zip')
        self.assertEqual(len(r.findings), 1)
        self.assertIn('double_ext', r.finding_codes)
        self.assertGreater(r.finding_count, 1)


class PrivateChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_report_entry_point_clean_archive_without_vt_key(self):
        payload = zipped([('notes.txt', b'hello'), ('map/data.csv', b'1,2')])
        async def download(_file_id, *, destination):
            destination.write(payload)
        bot = SimpleNamespace(download=AsyncMock(side_effect=download))
        message = SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE, id=1), text=None, caption=None, entities=[], caption_entities=[], photo=None,
            document=SimpleNamespace(file_name='test.zip', file_id='fixture', file_size=len(payload), mime_type='application/zip'), video=None,audio=None,voice=None,animation=None)
        with patch.object(main, 'VT_KEY', ''):
            reports = [r async for r in main.reports(bot,message,'ru')]
        bot.download.assert_awaited_once()
        verdict, suspicious, caption, _, result = reports[0]
        self.assertEqual(verdict, 'safe')
        self.assertFalse(suspicious)
        self.assertIn('прочитано файлов: 2', caption)
        self.assertNotIn('содержимое не проверяется', caption)
        details = file_context.describe(result,'ru')
        self.assertTrue(details['inspection']['complete'])
        self.assertEqual(details['inspection']['files'], 2)
