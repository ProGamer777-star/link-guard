"""One isolated, time/memory-bounded scan job. Never run a submitted file."""
import json
import sys

# Limit native decompressors before loading them. Railway runs Linux; on other
# platforms the parent still enforces a wall-clock timeout and byte limits.
try:
    import resource
except ImportError:
    resource = None
if resource is not None:
    resource.setrlimit(resource.RLIMIT_AS, (192 * 1024**2, 192 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

from archive_scan import scan
from checker import _classify_member, MAX_DOWNLOAD

if __name__ == '__main__':
    payload = sys.stdin.buffer.read(MAX_DOWNLOAD + 1)
    if len(payload) > MAX_DOWNLOAD:
        sys.exit(2)
    r = scan(payload, sys.argv[1], classify=_classify_member)
    print(json.dumps({
        'files': r.files, 'entries': r.entries, 'archives': r.archives,
        'expanded': r.expanded, 'skipped': r.skipped, 'findings': r.findings,
        'reviewed': r.reviewed, 'finding_count': r.finding_count,
        'finding_codes': sorted(r.finding_codes), 'issues': sorted(r.issues),
    }, ensure_ascii=True))
