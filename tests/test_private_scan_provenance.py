"""Private Telegram history provenance: exact known kinds, no guessing for mixed sources."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Document, Message, PhotoSize, Update
import checker
import main
import storage
from test_night_routing import ALICE, GROUP, DispatcherFixture

HOST1 = "caption-source.test"
HOST2 = "qr-source.test"


def host_result(url):
    host = url.split("://",1)[-1].split("/",1)[0]
    return checker.CheckResult(host,host,host,host,
                               flags=[checker.Flag("warning","check_incomplete","Synthetic incomplete check")])


class PrivateScanProvenance(DispatcherFixture):
    async def photo(self, codes, *, caption=None, document=False):
        if document:
            media = {"document":Document(file_id="offline-image",file_unique_id="offline-image",file_name="demo.png",
                                         mime_type="image/png",file_size=10)}
        else:
            media = {"photo":[PhotoSize(file_id="offline-image",file_unique_id="offline-image",width=100,height=100,file_size=10)]}
        message = Message(message_id=self.session.allocate(),chat=Chat(id=ALICE,type="private"),
                          from_user=self.user(ALICE),date=datetime.now(timezone.utc),caption=caption,**media)

        async def offline_download(_id,*,destination):
            destination.write(b"offline-test-image")
        async def fake_analyze(url,*args):
            return host_result(url)
        fake_file = checker.FileResult(name="demo.png",size=10,ext=".png",mime="image/png")
        self.update_id += 1
        with patch.object(self.bot,"download",side_effect=offline_download), \
             patch.object(main,"scan_qr",return_value=(codes,True)), \
             patch.object(main,"analyze_url",side_effect=fake_analyze), \
             patch.object(main,"check_file",AsyncMock(return_value=fake_file)):
            await main.dp.feed_update(self.bot,Update(update_id=self.update_id,message=message))

    async def kinds(self):
        return await storage._rows("SELECT target,kind FROM checks WHERE user_id = ? ORDER BY id",ALICE)

    async def test_plain_link_is_known_link_kind(self):
        with patch.object(main,"analyze_url",AsyncMock(return_value=host_result("https://"+HOST1))):
            await self.feed_message(ALICE,"https://"+HOST1+"/example")
        self.assertEqual(await self.kinds(),[(HOST1,"link")])

    async def test_qr_only_link_is_known_qr_kind(self):
        await self.photo(["https://"+HOST2+"/example"])
        self.assertEqual(await self.kinds(),[(HOST2,"qr")])

    async def test_mixed_image_caption_urls_stay_unknown_not_inferred_by_domain(self):
        await self.photo(["https://"+HOST2+"/example"],caption="https://"+HOST1+"/example")
        self.assertEqual(await self.kinds(),[(HOST1,None),(HOST2,None)])

    async def test_image_document_file_remains_file_even_with_mixed_links(self):
        await self.photo(["https://"+HOST2+"/example"],caption="https://"+HOST1+"/example",document=True)
        self.assertEqual(await self.kinds(),[("demo.png","file"),(HOST1,None),(HOST2,None)])

    async def test_qr_markers_are_qr_without_saving_decoded_secret_text(self):
        await self.photo(["SYNTHETIC-PRIVATE-QR-TEST","tg://login?token=synthetic-fixture"])
        self.assertEqual(await self.kinds(),[("QR","qr"),("QR tg://login","qr")])
        self.assertNotIn("SYNTHETIC-PRIVATE-QR-TEST",str(await storage.history(ALICE)))

    async def test_explicit_text_check_still_does_not_create_history(self):
        await self.feed_message(ALICE,"/check text")
        await self.feed_message(ALICE,"Пришли код подтверждения. Synthetic input.")
        self.assertEqual(await self.kinds(),[])
        await self.feed_message(ALICE,"Пришли код подтверждения.")
        rows = await self.kinds()
        self.assertEqual(len(rows),1)
        self.assertIsNone(rows[0][1])
        self.assertNotIn("Пришли",rows[0][0])

    async def test_legacy_add_check_and_group_passive_are_not_reclassified(self):
        await storage.add_check(ALICE,"legacy.test","warning")
        flagged = host_result("https://"+HOST1)
        flagged.flags.append(checker.Flag("critical","urlhaus","Synthetic fixture"))
        with patch.object(main,"analyze_url",AsyncMock(return_value=flagged)):
            await self.feed_message(ALICE,"https://"+HOST1,chat_id=GROUP)
        self.assertEqual(await self.kinds(),[("legacy.test",None)])
