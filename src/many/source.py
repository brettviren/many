"""Input: a named file or a stream such as standard input."""

import os

from .errors import PagerError

HEAD = 65536
_PACKED = {b"\x1f\x8b": "gzip", b"BZh": "bz2", b"\xfd7zXZ\x00": "lzma"}
_PACKED_SUFFIX = (".gz", ".bz2", ".xz")
_MAX_UNPACKED = 1 << 30


class Source:
    """Bytes to view.  Data is read only as far as it is asked for."""

    def __init__(self, path=None, fd=None, name=None):
        self.path = os.path.abspath(path) if path else None
        self.name = name or path or "standard input"
        self.fd = fd
        self.packed = False
        self._buffer = b""
        self._complete = False
        self.signature = None
        if path:
            self.open()

    def open(self):
        """(Re)open the file, forgetting data already read."""
        self.close()
        try:
            if os.path.isdir(self.path):
                raise PagerError(f"{self.name} is a directory")
            self.fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC)
            self.signature = self.stat()
        except OSError as err:
            raise PagerError(f"{self.name}: {err.strerror}") from None
        self._buffer = b""
        self._complete = False

    def close(self):
        if self.path and self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def stat(self):
        """Identity of the file's current content, or None if it is gone."""
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size, st.st_ino

    @property
    def folder(self):
        return os.path.dirname(self.path) if self.path else os.getcwd()

    @property
    def display_name(self):
        """Name used for type detection: compression suffixes are dropped."""
        name = os.path.basename(self.path) if self.path else ""
        if self.packed:
            for suffix in _PACKED_SUFFIX:
                name = name.removesuffix(suffix)
        return name

    def _read(self, size):
        while True:
            try:
                data = os.read(self.fd, size)
            except OSError as err:
                raise PagerError(f"{self.name}: {err.strerror}") from None
            if not data:
                self._complete = True
            return data

    def head(self):
        """The first bytes, or for a stream whatever arrives first."""
        if not self._buffer and not self._complete:
            self._buffer = self._read(HEAD)
            self._unpack()
        return self._buffer[:HEAD]

    def _unpack(self):
        for magic, module in _PACKED.items():
            if self._buffer.startswith(magic) and self.path:
                import importlib

                opener = importlib.import_module(module)
                try:
                    with opener.open(self.path) as fp:
                        self._buffer = fp.read(_MAX_UNPACKED)
                except (OSError, EOFError, ValueError) as err:
                    raise PagerError(f"{self.name}: {err}") from None
                self._complete = self.packed = True

    def data(self):
        """All of the content."""
        self.head()
        if not self._complete:
            parts = [self._buffer]
            while not self._complete:
                parts.append(self._read(1 << 20))
            self._buffer = b"".join(parts)
        return self._buffer

    def text(self):
        return decode(self.data())

    def take_stream(self):
        """Hand over ``(bytes read so far, fd or None)`` for incremental use."""
        self.head()
        return self._buffer, None if self._complete else self.fd


def decode(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        text = data.decode()
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return text.replace("\r\n", "\n") if "\r" in text else text
