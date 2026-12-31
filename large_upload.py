"""One bounded, authenticated large upload at a time; bytes never enter the database."""
from dataclasses import dataclass, field
import asyncio
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import time

from large_archive import DEFAULT_INPUT, DEFAULT_DISK_BUDGET, DISK_RESERVE, HARD_INPUT, MiB

CHUNK_SIZE=8*MiB
IDLE_TTL=10*60
ABS_TTL=45*60


def _limit(key, default, upper):
    try: return max(0,min(int(os.getenv(key,str(default))),upper))
    except ValueError: return default


class UploadError(Exception):
    def __init__(self,status,code,message):
        self.status,self.code,self.message=status,code,message


@dataclass
class Upload:
    owner:int
    token:str
    path:Path
    name:str
    size:int
    mime:str
    context:str|None
    created:float
    touched:float
    received:int=0
    busy:bool=False
    receiving:bool=False
    cancel_requested:bool=False
    cancel_event:asyncio.Event=field(default_factory=asyncio.Event,repr=False)
    digest:object=field(default_factory=hashlib.sha256)
    last_offset:int=-1
    last_hash:str=''
    context_snapshot:object=None


class Uploads:
    def __init__(self, *, root=None, clock=time.monotonic, max_size=None, disk_budget=None):
        self.enabled=True
        if root is None:
            # Use the writable application filesystem (not a potentially RAM-backed /tmp).
            self.root=Path(os.getenv('ANTISCAM_LARGE_TMP_DIR',str(Path(__file__).resolve().parent/'.antiscam-upload-cache')))
            try:
                self.root.mkdir(mode=0o700,exist_ok=True)
                if self.root.is_symlink() or (hasattr(os,'getuid') and self.root.stat().st_uid!=os.getuid()):
                    raise RuntimeError('invalid temporary upload directory')
                os.chmod(self.root,0o700)
            except (OSError,RuntimeError): self.enabled=False
        else:
            self.root=Path(root)
        self.max_size=_limit('ANTISCAM_LARGE_MAX_BYTES',DEFAULT_INPUT,HARD_INPUT) if max_size is None else max_size
        self.disk_budget=_limit('ANTISCAM_LARGE_DISK_BYTES',DEFAULT_DISK_BUDGET,8*1024**3) if disk_budget is None else disk_budget
        self.clock=clock
        self.current=None
        self.reap_stale()

    def reap_stale(self):
        if not self.enabled: return
        current=self.current.path.parent if self.current else None
        try:
            for previous in self.root.glob("antiscam-upload-*"):
                if previous!=current and previous.is_dir() and not previous.is_symlink() and previous.stat().st_mtime < time.time()-IDLE_TTL:
                    shutil.rmtree(previous,ignore_errors=True)
        except OSError: pass

    @property
    def limit(self):
        return max(0,min(self.max_size,self.disk_budget)) if self.enabled else 0

    @property
    def available_limit(self):
        """Advertise a lower cap if storage is unavailable or short on free space.

        An active job owns the slot; do not make its temporary disk footprint
        change the advertised cap for other accounts. Start still checks the
        actual free space after that slot is released.
        """
        if not self.enabled or self.current is not None:
            return self.limit
        try:
            return min(self.limit, max(0, shutil.disk_usage(self.root).free-DISK_RESERVE))
        except OSError:
            return 0

    def diagnostics(self):
        """Owner dashboard snapshot: coarse resource facts only, never job identity or path."""
        free = None
        if self.enabled:
            try:
                free = shutil.disk_usage(self.root).free
            except OSError:
                pass
        busy = self.current is not None
        available = self.limit if busy else min(self.limit, max(0, free - DISK_RESERVE)) if free is not None else 0
        return {"enabled": self.enabled, "busy": busy, "configured_max_bytes": self.max_size,
                "disk_budget_bytes": self.disk_budget, "available_limit_bytes": available, "disk_free_bytes": free}

    def cleanup(self):
        u=self.current
        if u and not u.busy and (self.clock()-u.touched>IDLE_TTL or self.clock()-u.created>ABS_TTL):
            self.remove(u)

    def remove(self,u):
        if self.current is not u: return
        self.current=None
        shutil.rmtree(u.path.parent,ignore_errors=True)

    def start(self,owner,name,size,mime,context=None):
        self.cleanup()
        if self.current: raise UploadError(409,'upload_busy','Сканер больших файлов занят. Попробуйте позже.')
        if type(size) is not int or not 0<size<=self.limit: raise UploadError(413,'too_large','Файл превышает лимит подробного анализа.')
        if shutil.disk_usage(self.root).free < size+DISK_RESERVE:
            raise UploadError(507,'disk_space','Недостаточно временного места на сервере.')
        folder=Path(tempfile.mkdtemp(prefix='antiscam-upload-',dir=self.root))
        path=folder/'payload'
        try:
            with path.open('xb'): pass
            os.chmod(path,0o600)
        except BaseException:
            shutil.rmtree(folder,ignore_errors=True); raise
        now=self.clock()
        self.current=Upload(owner,secrets.token_urlsafe(24),path,name,size,mime,context,now,now)
        return self.current

    def get(self,owner,token):
        self.cleanup(); u=self.current
        if not u or u.owner!=owner or not isinstance(token,str) or len(token)>64 or not hmac.compare_digest(token,u.token):
            raise UploadError(404,'upload_expired','Загрузка не найдена или устарела.')
        return u

    def append(self,u,offset,data):
        digest=hashlib.sha256(data).hexdigest()
        # Only the very last committed chunk is idempotent on a lost response.
        if offset==u.last_offset and hmac.compare_digest(digest,u.last_hash): return u.received
        if offset!=u.received or not data or len(data)!=min(CHUNK_SIZE,u.size-u.received):
            raise UploadError(409,'chunk_offset','Нарушена последовательность частей. Начните загрузку заново.')
        if shutil.disk_usage(self.root).free < len(data)+DISK_RESERVE:
            raise UploadError(507,'disk_space','Недостаточно временного места на сервере.')
        try:
            with u.path.open('r+b') as out:
                out.seek(offset); out.write(data); out.flush()
        except BaseException:
            self.remove(u); raise
        u.digest.update(data); u.received+=len(data);u.last_offset=offset;u.last_hash=digest;u.touched=self.clock()
        os.utime(u.path.parent,None)
        return u.received

    async def janitor(self):
        while True:
            await asyncio.sleep(30)
            self.cleanup()
            self.reap_stale()
