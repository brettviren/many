"""Input: a named file, a URL or a stream such as standard input."""

import os

from .errors import PagerError

HEAD = 65536
_PACKED = {b"\x1f\x8b": "gzip", b"BZh": "bz2", b"\xfd7zXZ\x00": "lzma"}
_PACKED_SUFFIX = (".gz", ".bz2", ".xz")
_MAX_UNPACKED = 1 << 30
_MAX_DOWNLOAD = 1 << 30


class Source:
    """Bytes to view.  Data is read only as far as it is asked for."""

    url = None
    mimetype = None  # what a server says that the content is
    origin = "standard input"  # for messages, where there is no path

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
    def base(self):
        """What relative links and images are relative to: a folder or a URL."""
        return self.folder

    @property
    def title(self):
        """A short name to show."""
        return os.path.basename(self.name)

    def _file_name(self):
        return os.path.basename(self.path) if self.path else ""

    @property
    def display_name(self):
        """Name used for type detection: compression suffixes are dropped."""
        name = self._file_name()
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

    def _whole(self):
        """The input as something to open again from its start, or None."""
        return self.path

    def _unpack(self):
        for magic, module in _PACKED.items():
            if self._buffer.startswith(magic) and (whole := self._whole()):
                import importlib

                opener = importlib.import_module(module)
                try:
                    with opener.open(whole) as fp:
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


class UrlSource(Source):
    """The content of a URL, which is kept in memory."""

    origin = "a URL"

    def __init__(self, url, timeout=20.0):
        super().__init__(name=url)
        self.url = url
        self.timeout = timeout
        self.install(self.download())

    def download(self):
        """Get the content anew, for `install`.  This may be slow."""
        from .remote import download

        return download(self.url, self.timeout, _MAX_DOWNLOAD, self.name)

    def install(self, reply):
        self.body, self._base, headers = reply
        self.mimetype = headers.get_content_type()
        self._charset = headers.get_content_charset()
        self._attachment = os.path.basename(headers.get_filename() or "")
        self._buffer = b""
        self._complete = self.packed = False

    def open(self):
        self.install(self.download())

    def stat(self):
        return None

    @property
    def base(self):
        return self._base  # after redirection

    @property
    def title(self):
        from urllib.parse import urlsplit

        return _url_name(self.url) or urlsplit(self.url).netloc

    def _file_name(self):
        names = [n for n in (self._attachment, _url_name(self._base), _url_name(self.url)) if n]
        return next((n for n in names if "." in n[1:]), names[0] if names else "")

    def _whole(self):
        import io

        return io.BytesIO(self.body)

    def head(self):
        if not self._complete:
            self._buffer, self._complete = self.body, True
            self._unpack()
            self._recode()
        return self._buffer[:HEAD]

    def _recode(self):
        """Make text UTF-8 if the server names another encoding.

        Servers often name one that is wrong, so valid UTF-8 is left as it is.
        """
        if not self._charset or self.packed or not self.mimetype.startswith(("text/", "application/")):
            return
        try:
            self._buffer.decode()
        except UnicodeDecodeError:
            try:
                self._buffer = self._buffer.decode(self._charset).encode()
            except (LookupError, ValueError):
                pass


def _url_name(url):
    """The last part of a URL's path."""
    from urllib.parse import unquote, urlsplit

    return os.path.basename(unquote(urlsplit(url).path).rstrip("/"))


def open_source(name, timeout=20.0):
    """The `Source` for a word of the command line: a file, a URL or "-"."""
    from .remote import is_remote

    if name == "-":
        return Source(fd=0)
    if is_remote(name):
        return UrlSource(name, timeout)
    if name[:7].lower() == "file://":
        from urllib.parse import unquote, urlsplit

        parts = urlsplit(name)
        if parts.netloc not in ("", "localhost"):
            raise PagerError(f"{name}: not a file of this host")
        return Source(unquote(parts.path), name=name)
    return Source(name)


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
