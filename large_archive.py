"""Streaming static inspection of large inputs; no submitted code is executed.
Only recognized nested containers are spooled to anonymous-name temporary files.
All scanned leaves are read incrementally with bounded CPU, bytes and metadata.
"""
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import time

from archive_scan import (_archive_kind, _unsafe_path, EICAR_SHA256, Inspection, Limit)

MiB = 1024**2
DEFAULT_INPUT = 650 * MiB
HARD_INPUT = 4 * 1024**3
# The existing plan has a 1 GB resource limit. Keep headroom on writable disk.
DEFAULT_DISK_BUDGET = 768 * MiB
DISK_RESERVE = 192 * MiB
MAX_EXPANDED = 4 * 1024**3
MAX_MEMBER = HARD_INPUT
MAX_ENTRIES = 8192
MAX_DEPTH = 6
TIME_LIMIT = 115
BLOCK = 128 * 1024


def _ext(name):
    return PurePosixPath(name.replace('\\', '/').lower().rstrip(' .')).suffix


def _type_flags(head, name, size, digest, report):
    ext = _ext(name)
    expected = {'.png': (b'\x89PNG\r\n\x1a\n',), '.jpg': (b'\xff\xd8\xff',), '.jpeg': (b'\xff\xd8\xff',),
                '.gif': (b'GIF87a', b'GIF89a')}.get(ext)
    if (expected and not head.startswith(expected)) or (ext == '.pdf' and b'%PDF-' not in head[:1024]):
        report.finding('content_mismatch', name)
    if digest == EICAR_SHA256:
        report.finding('test_signature', name)
    pe = int.from_bytes(head[60:64], 'little') if len(head) >= 64 and head.startswith(b'MZ') else -1
    if (64 <= pe <= len(head)-4 and head[pe:pe+4] == b'PE\x00\x00') or (len(head)>=16 and head.startswith(b'\x7fELF') and head[4] in (1,2) and head[5] in (1,2)):
        report.finding('executable_content', name)
    report.files += 1
    if len(report.reviewed) < 64:
        report.reviewed.append((name[:200], size))


def scan_path(path, name, *, classify, disk_budget=DEFAULT_DISK_BUDGET):
    path = Path(path)
    report = Inspection(deadline=time.monotonic()+TIME_LIMIT)
    disk_used = path.stat().st_size

    def count_entry():
        report.check()
        if report.entries >= MAX_ENTRIES:
            raise Limit
        report.entries += 1

    def scan_blocks(blocks, filename, depth, advertised=None, expanded=True, source_path=None):
        nonlocal disk_used
        report.check()
        if advertised is not None and (advertised < 0 or advertised > MAX_MEMBER or (expanded and advertised > MAX_EXPANDED-report.expanded)):
            raise Limit
        digest = hashlib.sha256()
        total = 0
        head = bytearray()
        spool = None
        spool_path = None
        spool_bytes = 0
        decided = False
        kind = None
        try:
            for block in blocks:
                report.check()
                if not block:
                    continue
                total += len(block)
                if total > MAX_MEMBER or (expanded and report.expanded + len(block) > MAX_EXPANDED):
                    raise Limit
                if expanded:
                    report.expanded += len(block)
                digest.update(block)
                if not decided:
                    # Buffer enough header bytes even if a decoder emits tiny pieces.
                    take = min(len(block), 1024-len(head))
                    head.extend(block[:take]); rest = block[take:]
                    if len(head) < 1024:
                        continue
                    kind = _archive_kind(bytes(head), _ext(filename)); decided=True
                    if kind and source_path is None:
                        if depth >= MAX_DEPTH: raise Limit
                        spool = tempfile.NamedTemporaryFile(dir=path.parent, prefix='inner-', delete=False)
                        spool_path=Path(spool.name)
                        pending=bytes(head)+rest
                    else:
                        head.extend(rest[:max(0,65536-len(head))]); pending=b''
                else:
                    if len(head)<65536: head.extend(block[:65536-len(head)])
                    pending=block if spool is not None else b''
                if pending:
                    if disk_used+len(pending)>disk_budget or shutil.disk_usage(path.parent).free < DISK_RESERVE+len(pending):
                        raise Limit
                    spool.write(pending); spool_bytes+=len(pending); disk_used+=len(pending)
            if advertised is not None and total != advertised:
                raise ValueError('incomplete entry')
            if not decided:
                kind = _archive_kind(bytes(head), _ext(filename))
                if kind and source_path is None:
                    if depth >= MAX_DEPTH or disk_used+len(head)>disk_budget or shutil.disk_usage(path.parent).free<DISK_RESERVE+len(head): raise Limit
                    spool=tempfile.NamedTemporaryFile(dir=path.parent,prefix='inner-',delete=False); spool_path=Path(spool.name)
                    spool.write(head); spool_bytes=len(head); disk_used+=spool_bytes
            if kind:
                if spool is not None: spool.close()
                visit_archive(source_path or spool_path, filename, depth, kind, bytes(head))
            else:
                _type_flags(bytes(head), filename, total, digest.hexdigest(), report)
        finally:
            if spool is not None:
                spool.close()
                try: spool_path.unlink(missing_ok=True)
                finally: disk_used-=spool_bytes

    def visit_archive(source, filename, depth, kind, head):
        report.archives += 1
        if depth >= MAX_DEPTH: raise Limit
        try:
            import libarchive
        except (ImportError, OSError):
            report.issue('archive_unsupported'); return
        raw_kind = kind in ('gz','bz2','xz')
        filt = {'gz':'gzip','bz2':'bzip2','xz':'xz'}.get(kind,'none')
        fmt={'rar':'rar5' if head.startswith(b'Rar!\x1a\x07\x01') else 'rar', '7zip':'7zip','zip':'zip','tar':'tar'}.get(kind,'raw')
        ext=_ext(filename)
        lower=filename.lower()
        if raw_kind and (ext in {'.tgz','.tbz2','.txz'} or lower.endswith(('.tar.gz','.tar.bz2','.tar.xz'))):
            fmt='tar'; raw_kind=False
        try:
            with libarchive.file_reader(str(source), format_name=fmt, filter_name=filt) as archive:
                for entry in archive:
                    count_entry()
                    inner=str(entry.pathname or '')
                    if raw_kind:
                        inner=filename.rsplit('.',1)[0].rsplit('!/',1)[-1] or 'member'
                    full=filename+'!/'+inner
                    if _unsafe_path(inner): report.finding('archive_path',full)
                    if entry.isdir: continue
                    if not entry.isreg or entry.islnk or entry.issym:
                        report.finding('archive_link',full); report.issue('archive_unreadable'); continue
                    for code in classify(inner.replace('\\','/').rsplit('/',1)[-1]): report.finding(code,full)
                    try:
                        scan_blocks(entry.get_blocks(block_size=BLOCK), full, depth+1, advertised=None if raw_kind else entry.size)
                    except Limit:
                        raise
                    except Exception as exc:
                        message=str(exc).lower()
                        report.issue('archive_encrypted' if any(s in message for s in ('encrypted','passphrase','password')) else 'archive_unreadable')
        except Limit:
            raise
        except Exception as exc:
            message=str(exc).lower()
            report.issue('archive_encrypted' if any(s in message for s in ('encrypted','passphrase','password')) else 'archive_unreadable')

    try:
        with path.open('rb') as source:
            head=source.read(1024);source.seek(0)
            kind=_archive_kind(head,_ext(name))
            if kind:
                visit_archive(path,name,0,kind,head)
            else:
                scan_blocks(iter(lambda:source.read(BLOCK), b''),name,0,path.stat().st_size,expanded=False,source_path=path)
    except Limit:
        report.issue('scan_limit')
    except Exception:
        report.issue('archive_unreadable')
    return report
