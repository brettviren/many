"""Persistent cache of results keyed by content hash and parameters.

Small values are rows in an sqlite3 database.  Images and documents are files
beside it.  Any failure disables the cache rather than the program.
"""

import os
import threading
import time

from . import __version__, paths

_SCHEMA = """
create table if not exists entry(
  key text primary key, value blob, size integer not null, used integer not null);
create table if not exists meta(name text primary key, value integer);
"""


def digest(*parts):
    """Hash text, bytes and simple values into a key."""
    from hashlib import blake2b

    h = blake2b(digest_size=20)
    for part in (__version__, *parts):
        data = part if isinstance(part, bytes) else str(part).encode("utf-8", "surrogatepass")
        h.update(b"%d:" % len(data))
        h.update(data)
    return h.hexdigest()


class Cache:
    def __init__(self, folder=None, enabled=True, max_mb=500):
        self.folder = folder or paths.cache_dir()
        self.enabled = enabled
        self.max_bytes = max_mb * 1_000_000
        self._local = threading.local()
        self._temp = None

    @property
    def files(self):
        """Folder for cached files, temporary when caching is off."""
        if self.enabled:
            try:
                return paths.private_dir(os.path.join(self.folder, "files"))
            except OSError:
                self.enabled = False
        if self._temp is None:
            import tempfile

            self._temp = tempfile.TemporaryDirectory(prefix="pager-")
        return self._temp.name

    def _db(self):
        db = getattr(self._local, "db", None)
        if db is None and self.enabled:
            import sqlite3

            try:
                paths.private_dir(self.folder)
                db = sqlite3.connect(os.path.join(self.folder, "cache.sqlite3"), timeout=2, isolation_level=None)
                db.execute("pragma journal_mode=wal")
                db.execute("pragma synchronous=off")
                db.executescript(_SCHEMA)
            except (OSError, sqlite3.Error):
                self.enabled = False
                return None
            self._local.db = db
        return db

    def get(self, key):
        """Return cached bytes or None."""
        db = self._db()
        if db is None:
            return None
        import sqlite3

        try:
            row = db.execute("select value, used from entry where key=?", (key,)).fetchone()
            if row is None:
                return None
            if time.time() - row[1] > 3600:
                db.execute("update entry set used=? where key=?", (int(time.time()), key))
            return row[0]
        except sqlite3.Error:
            return None

    def put(self, key, value):
        db = self._db()
        if db is None:
            return
        import sqlite3

        try:
            db.execute(
                "insert or replace into entry values(?,?,?,?)", (key, value, len(value), int(time.time()))
            )
        except sqlite3.Error:
            pass

    def get_json(self, key):
        import json

        raw = self.get(key)
        try:
            return None if raw is None else json.loads(raw)
        except ValueError:
            return None

    def put_json(self, key, value):
        import json

        self.put(key, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())

    def file(self, key, suffix, make):
        """Path of a cached file, calling ``make(path)`` to create it if absent.

        The file appears only once complete, so concurrent use is safe.
        """
        path = os.path.join(self.files, key + suffix)
        if os.path.exists(path):
            try:
                os.utime(path)
            except OSError:
                pass
            return path
        temp = f"{path[: -len(suffix) or None]}.{os.getpid()}.{threading.get_ident()}{suffix}"
        try:
            make(temp)
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return path

    def _entries(self):
        for item in os.scandir(self.files):
            if item.is_file(follow_symlinks=False):
                info = item.stat()
                yield info.st_mtime, info.st_size, item.path

    def usage(self):
        """Return ``(rows, row bytes, files, file bytes)``."""
        db = self._db()
        rows, size = db.execute("select count(*), coalesce(sum(size),0) from entry").fetchone() if db else (0, 0)
        files = list(self._entries())
        return rows, size, len(files), sum(f[1] for f in files)

    def prune(self, max_bytes=None):
        """Remove the least recently used entries beyond the size limit."""
        limit = self.max_bytes if max_bytes is None else max_bytes
        db = self._db()
        if db is None:
            return 0
        items = [(used, size, None, key) for key, size, used in db.execute("select key,size,used from entry")]
        items += [(used, size, path, None) for used, size, path in self._entries()]
        items.sort(key=lambda i: -i[0])
        total = removed = 0
        for _, size, path, key in items:
            total += size
            if total <= limit:
                continue
            removed += 1
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            else:
                db.execute("delete from entry where key=?", (key,))
        if removed:
            db.execute("vacuum")
        return removed

    def maybe_prune(self):
        """Prune at most once a day."""
        if not self.enabled or getattr(self._local, "db", None) is None:
            return
        import sqlite3

        db, now = self._db(), int(time.time())
        try:
            row = db.execute("select value from meta where name='pruned'").fetchone()
            if row and now - row[0] < 86400:
                return
            db.execute("insert or replace into meta values('pruned',?)", (now,))
            if row:
                self.prune()
        except (OSError, sqlite3.Error):
            pass
