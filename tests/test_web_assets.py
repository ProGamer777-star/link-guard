"""The bounded cache contains only public code; no per-account data or stale assets."""
import gzip
import tempfile
from pathlib import Path
import unittest
from web_assets import _gzip_bytes, accepts_gzip, MAX_SOURCE_BYTES

class StaticAssetsTests(unittest.TestCase):
    def test_quality_and_wildcard(self):
        for value in ('gzip', 'br, gzip;q=0.8', 'GZIP; Q=1', '*;q=0.5', 'gzip;q=1, identity;q=0.2'):
            self.assertTrue(accepts_gzip(value),value)
        for value in ('','identity','gzip;q=0','gzip;q=NaN','gzip;q=3','gzip;q=garbage','*;q=1,gzip;q=0','notgzip','gzip;q=0.2, identity;q=1'):
            self.assertFalse(accepts_gzip(value),value)

    def test_cache_uses_content_version_and_size_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'public.js';p.write_bytes(b'const test = "test";\n'*100)
            stat=p.stat();first=_gzip_bytes(str(p),stat.st_mtime_ns,stat.st_size)
            self.assertEqual(gzip.decompress(first),p.read_bytes())
            p.write_bytes(b'const updated = "updated";\n'*100)
            stat=p.stat();second=_gzip_bytes(str(p),stat.st_mtime_ns,stat.st_size)
            self.assertNotEqual(first,second);self.assertEqual(gzip.decompress(second),p.read_bytes())
            self.assertIsNone(_gzip_bytes(str(p),stat.st_mtime_ns,MAX_SOURCE_BYTES+1))
