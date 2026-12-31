"""Streaming tests use inert generated content, no external services."""
import gzip
import hashlib
import io
import os
import time
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import checker
import large_archive as scan
import large_upload as uploads


class StreamingArchiveTests(unittest.TestCase):
    def test_large_zip_member_and_nested_zip_without_retaining_files(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'archive';inner=io.BytesIO()
            with zipfile.ZipFile(inner,'w') as z: z.writestr('nested.txt',b'plain text')
            with zipfile.ZipFile(path,'w') as z:
                with z.open('big.txt','w') as out:
                    for _ in range(52): out.write(b'A'*1024**2)
                z.writestr('nested.zip',inner.getvalue())
            result=checker.FileResult('bundle.zip')
            checker.inspect_file_path(result,path,scan.DEFAULT_DISK_BUDGET)
            self.assertTrue(result.inspection.complete,result.inspection.issues)
            self.assertEqual(result.inspection.files,2)
            self.assertGreater(result.inspection.expanded,48*1024**2)
            self.assertEqual(list(Path(d).iterdir()),[path])

    def test_budget_and_corruption_are_incomplete(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'file';p.write_bytes(gzip.compress(b'A'*8192))
            with patch.object(scan,'MAX_EXPANDED',1024):
                r=scan.scan_path(p,'data.txt.gz',classify=checker._classify_member)
            self.assertFalse(r.complete);self.assertIn('scan_limit',r.issues)
            p.write_bytes(b'PK\x03\x04')
            self.assertFalse(scan.scan_path(p,'bad.zip',classify=checker._classify_member).complete)

    def test_7z_from_native_writer(self):
        import ctypes, libarchive
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'file';buf=ctypes.create_string_buffer(1024**2)
            with libarchive.memory_writer(buf,'7zip') as output:
                output.add_file_from_memory('note.txt',5,b'hello')
            p.write_bytes(buf.raw)
            r=scan.scan_path(p,'a.7z',classify=checker._classify_member)
            self.assertTrue(r.complete,r.issues); self.assertEqual(r.files,1)


class UploadRegistryTests(unittest.TestCase):
    def test_owner_idempotency_expiry_cleanup_and_single_job(self):
        with tempfile.TemporaryDirectory() as d,patch.object(uploads,'CHUNK_SIZE',4):
            now=[0.0];store=uploads.Uploads(root=d,clock=lambda:now[0],max_size=10,disk_budget=10)
            a=store.start(1,'x.zip',6,'application/zip')
            self.assertTrue(a.path.exists())
            with self.assertRaises(uploads.UploadError): store.get(2,a.token)
            with self.assertRaises(uploads.UploadError): store.start(2,'other.zip',3,'application/zip')
            self.assertEqual(store.append(a,0,b'1234'),4)
            self.assertEqual(store.append(a,0,b'1234'),4)
            with self.assertRaises(uploads.UploadError): store.append(a,0,b'1235')
            self.assertEqual(store.append(a,4,b'56'),6)
            self.assertEqual(a.digest.hexdigest(),hashlib.sha256(b'123456').hexdigest())
            path=a.path;now[0]=uploads.IDLE_TTL+1;store.cleanup();self.assertFalse(path.exists())
            self.assertIsNone(store.current)

    def test_stale_temp_directory_is_reaped_without_touching_other_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);stale=root/'antiscam-upload-old';stale.mkdir();(stale/'payload').write_bytes(b'temporary')
            other=root/'keep';other.mkdir();(other/'payload').write_bytes(b'keep')
            ts=time.time()-uploads.IDLE_TTL-10;os.utime(stale,(ts,ts));os.utime(other,(ts,ts))
            uploads.Uploads(root=root)
            self.assertFalse(stale.exists());self.assertTrue((other/'payload').exists())
