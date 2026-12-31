"""Benign ZIP structure fixtures; local JavaScript metadata worker only, no network."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SCRIPT = r"""
const fs=require('node:fs');
const {inspectZipInventory}=require(process.argv[1]);
const blob=new Blob([fs.readFileSync(process.argv[2])]);
let read=[];
const file={size:blob.size,slice(start,end){read.push(end-start);return blob.slice(start,end)}};
(async()=>{try{const inventory=await inspectZipInventory(file);console.log(JSON.stringify({ok:true,inventory,read}))}
catch(e){console.log(JSON.stringify({ok:false,code:e.code,read}))}})();
"""

@unittest.skipUnless(NODE, "local Node.js is needed to exercise the browser worker's pure metadata parser")
class ZipInventoryTests(unittest.TestCase):
    def inspect(self, data):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"fixture.zip";path.write_bytes(data)
            result=subprocess.run([NODE,"-e",SCRIPT,str(ROOT/"web/zip-inventory-worker.js"),str(path)],
                                  capture_output=True,text=True,timeout=12,check=True)
            return json.loads(result.stdout)

    def fixture(self):
        inner=io.BytesIO()
        with zipfile.ZipFile(inner,"w") as z:z.writestr("inner.txt",b"plain")
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("folder/",b"")
            z.writestr("folder/notes.txt",b"ordinary text")
            z.writestr("example.exe",b"harmless text fixture, not executable content")
            z.writestr("nested.zip",inner.getvalue())
        return archive.getvalue()

    def test_normal_metadata_counts_not_a_content_verdict(self):
        result=self.inspect(self.fixture());self.assertTrue(result["ok"],result)
        data=result["inventory"]
        self.assertEqual((data["entries"],data["files"],data["directories"]),(4,3,1))
        self.assertEqual((data["nestedByExtension"],data["executableByExtension"],data["encryptedEntries"]),(1,1,0))
        self.assertTrue(data["metadataComplete"])
        self.assertEqual(len(result["read"]),2)
        self.assertNotIn("notes.txt",json.dumps(data));self.assertNotIn("example.exe",json.dumps(data));self.assertNotIn("verdict",data)

    def test_zip64_directory_metadata_for_benign_archive(self):
        # Force the normal ZIP64 encoder on a tiny ordinary archive so the fixture
        # does not require large RAM or disk space.
        buf=io.BytesIO()
        with patch.object(zipfile,"ZIP64_LIMIT",64):
            with zipfile.ZipFile(buf,"w",allowZip64=True,compression=zipfile.ZIP_STORED) as z:
                z.writestr("note.txt",b"a"*128)
        result=self.inspect(buf.getvalue());self.assertTrue(result["ok"],result)
        self.assertEqual(result["inventory"]["declaredExpandedBytes"],128)
        self.assertTrue(result["inventory"]["metadataComplete"])

    def test_empty_zip_and_unreadable_metadata_are_distinct(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w"):pass
        result=self.inspect(buf.getvalue());self.assertTrue(result["ok"],result)
        self.assertEqual(result["inventory"]["entries"],0)
        self.assertFalse(self.inspect(b"not a zip file, ordinary text longer than twenty bytes")["ok"])
        self.assertFalse(self.inspect(self.fixture()[:-5])["ok"])

    def test_bound_entry_count_before_directory_read(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            for i in range(8193):z.writestr(f"ordinary-{i}.txt",b"")
        result=self.inspect(buf.getvalue())
        self.assertEqual((result["ok"],result["code"]),(False,"limit"))
        self.assertEqual(len(result["read"]),1)
