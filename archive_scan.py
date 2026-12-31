"""Bounded, non-executing file and archive inspection; never extract to disk.

This is static triage, not an antivirus engine. All limits apply to the entire
recursive scan. Unsupported, unreadable and truncated inputs remain incomplete.
"""
from dataclasses import dataclass, field
import bz2
import gzip
import hashlib
import io
import lzma
from pathlib import PurePosixPath
import stat
import tarfile
import time
import zipfile

MAX_EXPANDED = 48 * 1024**2
MAX_MEMBER = 20 * 1024**2
MAX_ENTRIES = 512
MAX_DEPTH = 4
TIME_LIMIT = 6.0
MAX_FINDINGS = 24
CHUNK = 64 * 1024
# SHA-256 of the standard harmless EICAR antivirus test file, not live malware.
EICAR_SHA256 = '275a021bbfb6489e54d471899f7db9d1663fc695ec2fe2a2c4538aabf651fd0f'
ARCHIVE_SUFFIXES = {'.zip', '.rar', '.7z', '.tar', '.gz', '.bz2', '.xz', '.tgz', '.tbz2', '.txz'}


class Limit(Exception):
    pass


@dataclass
class Inspection:
    files: int = 0
    entries: int = 0
    archives: int = 0
    expanded: int = 0
    skipped: int = 0
    findings: list = field(default_factory=list)
    reviewed: list = field(default_factory=list)
    finding_count: int = 0
    finding_codes: set = field(default_factory=set)
    issues: set = field(default_factory=set)
    deadline: float = field(default_factory=lambda: time.monotonic() + TIME_LIMIT)

    @property
    def complete(self):
        return not self.issues

    def issue(self, code):
        self.issues.add(code)
        self.skipped += 1

    def finding(self, code, name):
        self.finding_count += 1
        self.finding_codes.add(code)
        if len(self.findings) < MAX_FINDINGS:
            self.findings.append((code, name[:200]))

    def check(self):
        if time.monotonic() > self.deadline:
            raise Limit

    def entry(self):
        self.check()
        if self.entries >= MAX_ENTRIES:
            raise Limit
        self.entries += 1

    def read(self, source, advertised=None):
        limit = min(MAX_MEMBER, MAX_EXPANDED - self.expanded)
        if advertised is not None and (advertised < 0 or advertised > limit):
            raise Limit
        data = bytearray()
        while True:
            self.check()
            part = source.read(min(CHUNK, limit - len(data) + 1))
            if not part:
                break
            if len(data) + len(part) > limit:
                raise Limit
            data.extend(part)
            self.expanded += len(part)
        if advertised is not None and len(data) != advertised:
            raise ValueError('incomplete entry')
        return bytes(data)


def _archive_kind(data, ext):
    if data.startswith((b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08')):
        return 'zip'
    if data.startswith(b'Rar!\x1a\x07'):
        return 'rar'
    if data.startswith(b'7z\xbc\xaf\x27\x1c'):
        return '7zip'
    if data.startswith(b'\x1f\x8b'):
        return 'gz'
    if data.startswith(b'BZh'):
        return 'bz2'
    if data.startswith(b'\xfd7zXZ\x00'):
        return 'xz'
    if len(data) >= 512 and data[257:262] == b'ustar':
        return 'tar'
    return {'.zip':'zip', '.tar':'tar', '.gz':'gz', '.tgz':'gz', '.bz2':'bz2', '.tbz2':'bz2', '.xz':'xz', '.txz':'xz', '.rar':'rar', '.7z':'7zip'}.get(ext)


def _unsafe_path(name):
    path = name.replace('\\', '/')
    return path.startswith('/') or '..' in path.split('/') or (len(path) >= 2 and path[1] == ':')


def scan(data, name, *, classify):
    report = Inspection()

    def visit(payload, filename, depth):
        report.check()
        ext = PurePosixPath(filename.replace('\\','/').lower().rstrip(' .')).suffix
        expected = {'.png': (b'\x89PNG\r\n\x1a\n',), '.jpg': (b'\xff\xd8\xff',),
                    '.jpeg': (b'\xff\xd8\xff',), '.gif': (b'GIF87a', b'GIF89a')}.get(ext)
        if (expected and not payload.startswith(expected)) or (ext == '.pdf' and b'%PDF-' not in payload[:1024]):
            report.finding('content_mismatch', filename)
        if hashlib.sha256(payload).hexdigest() == EICAR_SHA256:
            report.finding('test_signature', filename)
        pe_offset = int.from_bytes(payload[60:64], 'little') if len(payload) >= 64 and payload.startswith(b'MZ') else -1
        if (64 <= pe_offset <= len(payload) - 4 and payload[pe_offset:pe_offset+4] == b'PE\x00\x00') or (len(payload) >= 16 and payload.startswith(b'\x7fELF') and payload[4] in (1, 2) and payload[5] in (1, 2)):
            report.finding('executable_content', filename)
        kind = _archive_kind(payload, ext)
        if kind is None:
            report.files += 1
            if len(report.reviewed) < 64:
                report.reviewed.append((filename[:200], len(payload)))
            return
        report.archives += 1
        if depth >= MAX_DEPTH:
            report.issue('scan_limit')
            return

        def member(path, source, size=None):
            for code in classify(path.replace('\\','/').rsplit('/',1)[-1]):
                report.finding(code, filename + '!/' + path)
            try:
                content = report.read(source, size)
            except Limit:
                raise
            except Exception:
                report.issue('archive_unreadable')
                return
            visit(content, filename + '!/' + path, depth + 1)

        try:
            if kind in {'rar', '7zip'}:
                # Native decoder only runs in the resource-limited worker in production.
                try:
                    import libarchive
                except (ImportError, OSError):
                    report.issue('archive_unsupported')
                    return
                format_name = ('rar5' if payload.startswith(b'Rar!\x1a\x07\x01') else 'rar') if kind == 'rar' else '7zip'
                with libarchive.memory_reader(payload, format_name=format_name, filter_name='none') as archive:
                    for entry in archive:
                        report.entry()
                        path = str(entry.pathname or '')
                        if _unsafe_path(path):
                            report.finding('archive_path', filename + '!/' + path)
                        if entry.isdir:
                            continue
                        if not entry.isreg or entry.islnk or entry.issym:
                            report.finding('archive_link', filename + '!/' + path)
                            report.issue('archive_unreadable')
                            continue
                        for code in classify(path.replace('\\','/').rsplit('/',1)[-1]):
                            report.finding(code, filename + '!/' + path)
                        limit = min(MAX_MEMBER, MAX_EXPANDED - report.expanded)
                        if entry.size is None or entry.size < 0 or entry.size > limit:
                            raise Limit
                        inner = bytearray()
                        for block in entry.get_blocks(block_size=CHUNK):
                            report.check()
                            if len(inner) + len(block) > limit:
                                raise Limit
                            inner.extend(block)
                            report.expanded += len(block)
                        if len(inner) != entry.size:
                            raise ValueError('incomplete entry')
                        visit(bytes(inner), filename + '!/' + path, depth+1)
            elif kind == 'zip':
                # Bound central-directory metadata before materializing member objects.
                end = zipfile._EndRecData(io.BytesIO(payload))
                if end is None:
                    raise ValueError('missing directory')
                if end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ENTRIES or end[zipfile._ECD_SIZE] > 2 * 1024**2:
                    raise Limit
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    for entry in archive.infolist():
                        report.entry()
                        if _unsafe_path(entry.filename):
                            report.finding('archive_path', filename + '!/' + entry.filename)
                        if entry.is_dir():
                            continue
                        mode = entry.external_attr >> 16
                        if stat.S_ISLNK(mode):
                            report.finding('archive_link', filename + '!/' + entry.filename)
                            report.issue('archive_unreadable')
                            continue
                        if entry.flag_bits & 1:
                            report.issue('archive_encrypted')
                            continue
                        try:
                            with archive.open(entry) as source:
                                member(entry.filename, source, entry.file_size)
                        except Limit:
                            raise
                        except Exception:
                            report.issue('archive_unreadable')
            elif kind == 'tar':
                # The input is already uncompressed and bounded. No extract()/extractall().
                with tarfile.open(fileobj=io.BytesIO(payload), mode='r:') as archive:
                    for entry in archive:
                        report.entry()
                        if _unsafe_path(entry.name):
                            report.finding('archive_path', filename + '!/' + entry.name)
                        if entry.isdir():
                            continue
                        if not entry.isfile() or entry.issparse():
                            report.finding('archive_link', filename + '!/' + entry.name)
                            report.issue('archive_unreadable')
                            continue
                        source = archive.extractfile(entry)
                        if source is None:
                            report.issue('archive_unreadable')
                        else:
                            with source:
                                member(entry.name, source, entry.size)
            else:
                # Bounded decompression, including XZ dictionary memory. Do not ignore
                # trailing compressed members: a non-empty unused tail is incomplete.
                if kind in {'xz', 'bz2'}:
                    decoder = lzma.LZMADecompressor(memlimit=32*1024**2) if kind == 'xz' else bz2.BZ2Decompressor()
                    limit = min(MAX_MEMBER, MAX_EXPANDED - report.expanded)
                    content = decoder.decompress(payload, max_length=limit+1)
                    if len(content)>limit:
                        raise Limit
                    if not decoder.eof or decoder.unused_data:
                        report.issue('archive_unreadable')
                        return
                    report.expanded += len(content)
                else:
                    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as source:
                        content = report.read(source)
                inner = filename.rsplit('.',1)[0] or 'member'
                if ext in {'.tgz','.tbz2','.txz'}:
                    inner += '.tar'
                report.entry()
                for code in classify(inner):
                    report.finding(code, inner)
                visit(content, inner, depth+1)
        except Limit:
            report.issue('scan_limit')
        except Exception as exc:
            message = str(exc).lower()
            report.issue('archive_encrypted' if any(word in message for word in ('encrypted', 'passphrase', 'password')) else 'archive_unreadable')

    try:
        visit(data, name, 0)
    except Limit:
        report.issue('scan_limit')
    return report
