"""QR orchestration tests: no raw decoded secrets or live network."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.enums import ChatType

import main
from checker import FileResult


def message(*,photo=None,document=None):
    return SimpleNamespace(chat=SimpleNamespace(type=ChatType.PRIVATE,id=1),text=None,caption=None,
                           entities=[],caption_entities=[],photo=photo,document=document,video=None,audio=None,voice=None,animation=None)


async def collect(bot,msg):
    return [result async for result in main.reports(bot,msg,'ru')]


class QrRouting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def download(*args, destination, **kwargs):
            destination.write(b'fake-test-image')
        self.bot=SimpleNamespace(download=AsyncMock(side_effect=download))
        self.photo=SimpleNamespace(file_id='mock_photo',file_size=10)

    async def test_nonlink_text_redacted_and_not_safe(self):
        with patch.object(main,'scan_qr',return_value=(['SENSITIVE-TEST-ONLY-DO-NOT-ECHO'],True)):
            out=await collect(self.bot,message(photo=[self.photo]))
        self.assertEqual(out[0][0],'warning')
        self.assertNotIn('SENSITIVE-TEST',str(out))
        self.assertEqual(out[0][3],'QR')

    async def test_incomplete_decode_not_reported_as_no_qr(self):
        with patch.object(main,'scan_qr',return_value=([],False)):
            out=await collect(self.bot,message(photo=[self.photo]))
        self.assertEqual(out[0][2],main.TEXTS['ru']['check_failed'])
        self.assertNotEqual(out[0][2],main.TEXTS['ru']['no_qr'])

    async def test_oversize_photo_not_downloaded(self):
        with patch.object(main,'scan_qr') as scan:
            out=await collect(self.bot,message(photo=[SimpleNamespace(file_id='mock-large',file_size=main.MAX_IMAGE+1)]))
        self.bot.download.assert_not_awaited();scan.assert_not_called()
        self.assertEqual(out[0][2],main.TEXTS['ru']['check_failed'])

    async def test_image_document_with_qr_still_file_triaged(self):
        doc=SimpleNamespace(file_id='mock-doc',file_size=10,mime_type='image/png')
        result=FileResult(name='sample.png',flags=[('warning','file_unverified',{})])
        url_result=('warning',False,'synthetic passive result','example.test',None)
        with patch.object(main,'scan_qr',return_value=(['https://example.test/'],True)), \
             patch.object(main,'check_file',AsyncMock(return_value=result)) as file_check, \
             patch.object(main,'url_report',AsyncMock(return_value=url_result)) as url_check:
            out=await collect(self.bot,message(document=doc))
        file_check.assert_awaited_once();url_check.assert_awaited_once()
        self.assertEqual(len(out),2)
        self.assertEqual(out[0][3],'sample.png')
