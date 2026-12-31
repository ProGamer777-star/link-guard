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

    def test_diagnostics_returns_only_coarse_resource_facts(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            store=uploads.Uploads(root=d,max_size=650*scan.MiB,disk_budget=768*scan.MiB)
            with patch.object(uploads.shutil,"disk_usage",return_value=SimpleNamespace(free=scan.DISK_RESERVE+200*scan.MiB)):
                data=store.diagnostics()
                self.assertEqual(set(data),{"enabled","busy","configured_max_bytes","disk_budget_bytes","available_limit_bytes","disk_free_bytes"})
                self.assertTrue(data["enabled"])
                self.assertFalse(data["busy"])
                self.assertEqual(data["available_limit_bytes"],200*scan.MiB)
                job=store.start(1,"private.txt",1,"text/plain")
                data=store.diagnostics()
                self.assertTrue(data["busy"])
                self.assertEqual(data["available_limit_bytes"],650*scan.MiB)
                self.assertNotIn("private.txt",str(data))
                self.assertNotIn(job.token,str(data))
                store.remove(job)
            with patch.object(uploads.shutil,"disk_usage",side_effect=OSError("unavailable")):
                data=store.diagnostics()
                self.assertIsNone(data["disk_free_bytes"])
                self.assertEqual(data["available_limit_bytes"],0)

    def test_absolute_lifetime_does_not_extend_with_recent_chunks(self):
        with tempfile.TemporaryDirectory() as d,patch.object(uploads,"CHUNK_SIZE",1):
            clock=[0.0]
            store=uploads.Uploads(root=d,clock=lambda:clock[0],max_size=10,disk_budget=10)
            job=store.start(1,"note.txt",9,"text/plain")
            for i in range(5):
                clock[0]=(i+1)*9*60-1
                self.assertIs(store.get(1,job.token),job)
                self.assertEqual(store.append(job,i,b"x"),i+1)
            # Even with a just-committed chunk, the total 45-minute cap wins.
            clock[0]=uploads.ABS_TTL+1
            self.assertLess(clock[0]-job.touched,uploads.IDLE_TTL)
            with self.assertRaises(uploads.UploadError) as e:
                store.get(1,job.token)
            self.assertEqual(e.exception.status,404)
            self.assertIsNone(store.current)
            self.assertFalse(job.path.exists())

    def test_advertised_limit_respects_disk_reserve_even_if_disk_query_fails(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            store=uploads.Uploads(root=d,max_size=650*scan.MiB,disk_budget=768*scan.MiB)
            with patch.object(uploads.shutil,"disk_usage",return_value=SimpleNamespace(free=scan.DISK_RESERVE+200*scan.MiB)):
                self.assertEqual(store.available_limit,200*scan.MiB)
                self.assertEqual(store.limit,650*scan.MiB)
                with self.assertRaises(uploads.UploadError) as e:
                    store.start(1,"too-big.zip",201*scan.MiB,"application/zip")
                self.assertEqual(e.exception.status,507)
            with patch.object(uploads.shutil,"disk_usage",side_effect=OSError("unavailable")):
                self.assertEqual(store.available_limit,0)
            with patch.object(uploads.shutil,"disk_usage",return_value=SimpleNamespace(free=scan.DISK_RESERVE+10*scan.MiB)):
                self.assertEqual(store.available_limit,10*scan.MiB)
                job=store.start(1,"note.txt",1,"text/plain")
                # Other accounts see the nominal limit until the one occupied slot is released.
                self.assertEqual(store.available_limit,650*scan.MiB)
                store.remove(job)
                self.assertEqual(store.available_limit,10*scan.MiB)

    def test_stale_temp_directory_is_reaped_without_touching_other_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);stale=root/'antiscam-upload-old';stale.mkdir();(stale/'payload').write_bytes(b'temporary')
            other=root/'keep';other.mkdir();(other/'payload').write_bytes(b'keep')
            ts=time.time()-uploads.IDLE_TTL-10;os.utime(stale,(ts,ts));os.utime(other,(ts,ts))
            uploads.Uploads(root=root)
            self.assertFalse(stale.exists());self.assertTrue((other/'payload').exists())
