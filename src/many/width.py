"""Display width of text in terminal cells, using only the standard library."""

import re
from functools import lru_cache
from unicodedata import category, east_asian_width

_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def clean(text):
    """Make control characters visible so that content can not drive the terminal.

    Newline and tab are left alone.  Bidirectional overrides are shown as code
    points since they can make source code read differently than it executes.
    """
    if _CONTROL.search(text) is None:
        return text

    def show(m):
        n = ord(m[0])
        if n < 0x20:
            return "^" + chr(n + 64)
        if n == 0x7F:
            return "^?"
        return f"<{n:02X}>" if n < 0x100 else f"<U+{n:04X}>"

    return _CONTROL.sub(show, text)


@lru_cache(8192)
def char_width(c):
    n = ord(c)
    if n < 0x300:
        return 1
    if n in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF) or 0xFE00 <= n <= 0xFE0F:
        return 0
    if 0x1F3FB <= n <= 0x1F3FF:
        return 0  # skin tone, joins the preceding emoji
    if category(c) in ("Mn", "Me"):
        return 0
    return 2 if east_asian_width(c) in "WF" else 1


def clusters(text):
    """Yield ``(cluster, width)`` for user-perceived characters of `text`."""
    if text.isascii():
        for c in text:
            yield c, 1
        return
    cur, width, join, flag = "", 0, False, False
    for c in text:
        w = char_width(c)
        regional = 0x1F1E6 <= ord(c) <= 0x1F1FF
        if cur and (w == 0 or join or (regional and flag)):
            cur += c
            if c == "\ufe0f" or (regional and flag):
                width = 2
            join = c == "\u200d"
            flag = False
            continue
        if cur:
            yield cur, width
        cur, width, join, flag = c, w, False, regional
    if cur:
        yield cur, width


@lru_cache(4096)
def _wide_width(text):
    return sum(w for _, w in clusters(text))


def text_width(text):
    return len(text) if text.isascii() else _wide_width(text)


def cut(text, width):
    """Split `text` so that the first part fits within `width` cells."""
    if text.isascii():
        return text[:width], text[width:]
    used = pos = 0
    for cluster, w in clusters(text):
        if used + w > width:
            break
        used += w
        pos += len(cluster)
    return text[:pos], text[pos:]


def fit(text, width, ellipsis="…"):
    """Shorten `text` to `width` cells, marking any removal."""
    if text_width(text) <= width:
        return text
    if width <= 0:
        return ""
    return cut(text, width - 1)[0] + ellipsis
