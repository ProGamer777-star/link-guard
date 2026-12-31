"""Small public Mini App assets: cache only compressed local bytes in process.

Prewarm at startup and recompress only on a cache miss for a new file version.
Only explicitly routed local files enter the bounded cache. There is no network
lookup, user data or private API compression. Responses remain no-store.
"""
import asyncio
from functools import lru_cache
import gzip
from pathlib import Path

from aiohttp import web

MAX_SOURCE_BYTES = 2 * 1024**2


def accepts_gzip(header: str) -> bool:
    """Respect explicit zero quality and explicit preference for identity."""
    if not isinstance(header, str) or len(header) > 1024:
        return False
    gzip_q, identity_q, wildcard_q = [], [], []
    for item in header.split(','):
        coding, *params = item.strip().lower().split(';')
        if coding not in ('gzip', 'identity', '*'):
            continue
        quality = 1.0
        for param in params:
            name, sep, value = param.strip().partition('=')
            if name == 'q':
                try:
                    quality = float(value) if sep else 0.0
                except ValueError:
                    quality = 0.0
                if not 0 <= quality <= 1:
                    quality = 0.0
        {'gzip': gzip_q, 'identity': identity_q, '*': wildcard_q}[coding].append(quality)
    qualities = gzip_q if gzip_q else wildcard_q
    if not qualities:
        return False
    preferred = min(qualities)
    return preferred > 0 and (not identity_q or preferred >= max(identity_q))


@lru_cache(maxsize=8)
def _gzip_bytes(path: str, mtime_ns: int, size: int):
    if not 0 < size <= MAX_SOURCE_BYTES:
        return None
    try:
        source = Path(path)
        with source.open('rb') as stream:
            raw = stream.read(MAX_SOURCE_BYTES+1)
        after = source.stat()
        if len(raw) != size or after.st_mtime_ns != mtime_ns or after.st_size != size:
            return None
        encoded = gzip.compress(raw, compresslevel=6, mtime=0)
        return encoded if len(encoded) < size else None
    except (OSError, ValueError):
        return None


def _warm_one(path: Path):
    try:
        info = path.stat()
        return _gzip_bytes(str(path), info.st_mtime_ns, info.st_size)
    except OSError:
        return None


async def warm_assets(paths: tuple[Path, ...]):
    """Precompute the few public assets before accepting traffic."""
    for path in paths:
        await asyncio.to_thread(_warm_one, path)


async def public_static(request, path: Path, content_type: str):
    headers = {'Content-Type': content_type, 'Vary': 'Accept-Encoding'}
    if 'Range' not in request.headers and accepts_gzip(request.headers.get('Accept-Encoding','')):
        try:
            data = await asyncio.to_thread(_warm_one, path)
        except OSError:
            data = None
        if data is not None:
            headers['Content-Encoding'] = 'gzip'
            return web.Response(body=data,headers=headers)
    return web.FileResponse(path,headers=headers)
