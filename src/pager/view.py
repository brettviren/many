"""Views: the sequences of display lines that the viewer scrolls through.

`TextView` styles lines when they are painted, so size and speed of the input
matter little.  `DocView` holds lines that `pager.layout` made in advance.
"""

import os
import re
import stat
from bisect import bisect_right
from functools import cached_property

from . import ansi
from .lines import Line, Span, cut_rows, expand_tabs
from .style import PLAIN
from .width import clean

CHUNK = 1 << 18
EAGER = 64_000_000  # larger files are read only as far as needed


class LineStore:
    """Lines of text, read from a file descriptor as they are needed."""

    def __init__(self, data=b"", fd=None, squeeze=False):
        import codecs

        self.lines = []
        self.styles = {}  # line index to the style carried over from before
        self.fd = fd
        self.size = 0
        self.squeeze = squeeze
        self._style = PLAIN
        self._tail = ""
        self._open_tail = False
        self._decode = codecs.getincrementaldecoder("utf-8")("backslashreplace").decode
        self.feed(data, final=fd is None)

    @property
    def complete(self):
        return self.fd is None

    @cached_property
    def file_size(self):
        """Size of the input if it is a regular file, else None."""
        try:
            info = os.fstat(self.fd)
        except (OSError, TypeError):
            return None
        return info.st_size if stat.S_ISREG(info.st_mode) else None

    @property
    def eager(self):
        """Whether to read to the end when idle, to know the number of lines."""
        return self.fd is not None and self.file_size is not None and self.file_size <= EAGER

    def _drop_tail(self):
        """Take back an unfinished last line so that more can be added."""
        if self._open_tail:
            self.lines.pop()
            self.styles.pop(len(self.lines), None)
            self._open_tail = False

    def feed(self, data, final=False):
        self.size += len(data)
        text = self._tail + self._decode(data, final)
        self._drop_tail()
        if "\r" in text:
            text = text.replace("\r\n", "\n")
        parts = text.split("\n")
        self._tail = parts.pop()
        self._add(parts)
        if self._tail:
            # Show an unfinished line, but keep it for the next feed.
            style = self._style
            self._add([self._tail])
            self._style = style
            self._open_tail = True

    def _add(self, parts):
        lines = self.lines
        if self.squeeze:
            kept = []
            last_blank = bool(lines) and not lines[-1].strip()
            for part in parts:
                blank = not part.strip()
                if not (blank and last_blank):
                    kept.append(part)
                last_blank = blank
            parts = kept
        base = len(lines)
        for i, part in enumerate(parts):
            if self._style is not PLAIN:
                self.styles[base + i] = self._style
            if "\x1b" in part:
                style = ansi.end_style(part, self._style)
                self._style = PLAIN if style == PLAIN else style
        lines += parts

    def read(self):
        """Read one chunk, returning whether there may be more."""
        if self.fd is None:
            return False
        try:
            data = os.read(self.fd, CHUNK)
        except InterruptedError:
            return True
        except OSError:
            data = b""
        if data:
            self.feed(data)
        else:
            self.fd = None
            self.feed(b"", final=True)
        return bool(data)

    def text(self):
        return "\n".join(self.lines)


class TextView:
    """Text, terminal output or source code, one `Line` per input line."""

    is_document = False
    title = None
    headings = ()

    def __init__(self, store, ctx, lang=None, tokens=None):
        self.store = store
        self.ctx = ctx
        self.lang = lang
        self.tokens = tokens
        self._made = {}
        self._made_for = None

    def __len__(self):
        return len(self.store.lines)

    @property
    def complete(self):
        return self.store.complete

    def set_tokens(self, tokens):
        self.tokens = tokens
        self._made.clear()

    def line(self, i):
        size = len(self.store.lines)
        if self._made_for != size:
            # The last line may have grown.
            self._made.clear()
            self._made_for = size
        line = self._made.get(i)
        if line is None:
            if len(self._made) > 5000:
                self._made.clear()
            spans = expand_tabs(self._spans(i), self.ctx.cfg["tab_width"])
            line = self._made[i] = Line(spans, block=i, wrap=True)
        return line

    def region(self, i):
        """The lines that a selection from line `i` should stay within."""
        return range(len(self))

    def first(self, i, free):
        return 0

    def selected_text(self, start, end, free):
        """The source between two ``(line, offset)`` positions."""
        rows = ["".join(s.text for s in self._spans(i)) for i in range(start[0], end[0] + 1)]
        return cut_rows(rows, start[1], end[1], self.ctx.cfg["tab_width"])

    def _spans(self, i):
        ctx = self.ctx
        if self.tokens is not None and i < len(self.tokens):
            code = ctx.theme.code
            spans = []
            for name, text in self.tokens[i]:
                if name == "ansi":
                    spans += ansi.parse_line(text)[0]
                else:
                    spans.append(Span(clean(text), code(self.lang, name)))
        else:
            spans, _ = ansi.parse_line(self.store.lines[i], self.store.styles.get(i, PLAIN))
        return spans


class HexStore:
    """A hex dump, made a line at a time."""

    complete = True
    styles = {}
    fd = None
    eager = False

    def __init__(self, data):
        self.size = len(data)
        self.lines = _HexLines(data)


class _HexLines:
    def __init__(self, data):
        self.data = data

    def __len__(self):
        return -(-len(self.data) // 16)

    def __getitem__(self, i):
        part = self.data[i * 16 : i * 16 + 16]
        left, right = part[:8].hex(" "), part[8:].hex(" ")
        chars = "".join(chr(b) if 32 <= b < 127 else "." for b in part)
        return f"{i * 16:08x}  {left:<23}  {right:<23}  {chars}"


class DocView:
    """The laid out lines of a document."""

    is_document = True
    complete = True

    def __init__(self, lines, headings=(), title=None, pages=(), tab_width=8):
        self.lines = lines
        self.tab_width = tab_width
        self.pages = list(pages)  # first line of each page of paged content
        self.headings = list(headings)  # (line index, level, text)
        self.title = title
        self._starts = None
        self._rows = None

    def __len__(self):
        return len(self.lines)

    def line(self, i):
        return self.lines[i]

    def rows_before(self, i):
        """Number of terminal rows above a line."""
        if self._rows is None:
            from itertools import accumulate

            self._rows = list(accumulate((line.height for line in self.lines), initial=0))
        return self._rows[i]

    def heading_at(self, i):
        """Text of the heading of the section that contains a line."""
        if self._starts is None:
            self._starts = [h[0] for h in self.headings]
        at = bisect_right(self._starts, i) - 1
        return self.headings[at][2] if at >= 0 else None

    def region(self, i):
        """The lines that a selection from line `i` should stay within.

        They are the code of a source block or else the innermost quote, note
        or such.  None means that there is no limit.
        """
        line = self.lines[i]
        if line.code is not None:
            found = self._around(i, lambda x: x.code is not None and x.code.rows is line.code.rows)
            code = [n for n in found if self.lines[n].code.row is not None]
            return range(code[0], code[-1] + 1) if code else range(0)
        if line.sections:
            return self._around(i, lambda x: line.sections[0] in x.sections)
        return None

    def button_region(self, i, button):
        """The lines that a button on line `i` selects."""
        if button.skip is None:
            return range(0)
        table = self.lines[i].table
        found = self.region(i) if table is None else self._around(i, lambda x: x.table is table)
        return range(max(found.start, i + button.skip), found.stop)

    def find_link(self, link):
        """The ``(line, start, end)`` of the text with a link, or None."""
        for i, line in enumerate(self.lines):
            at = self.first(i, True)
            for text, style in (*line.prefix, *line.spans):
                if style.link == link:
                    return i, at, at + len(text)
                at += len(text)
        return None

    def _around(self, i, test):
        first, last = i, i + 1
        while first and test(self.lines[first - 1]):
            first -= 1
        while last < len(self.lines) and test(self.lines[last]):
            last += 1
        return range(first, last)

    def first(self, i, free):
        """Offset of the first character of a line that can be selected.

        Offsets count from the start of the text, so those in its prefix are
        negative.  A `free` selection covers all that is on the screen.
        """
        line = self.lines[i]
        if free:
            return -sum(len(s.text) for s in line.prefix)
        if line.code is not None or line.cont is not None:
            return 0
        return -sum(len(s.text) for s in line.prefix[len(line.prefix) - line.lead :])

    def selected_text(self, start, end, free):
        """The text between two ``(line, offset)`` positions.

        It is as on the screen if `free`.  Else code is as in the source, and
        wrapped lines are joined.
        """
        out = []
        i = start[0]
        while i <= end[0]:
            line, at = self.lines[i], i
            i += 1
            if line.frame:
                continue
            low = start[1] if at == start[0] else self.first(at, free)
            if line.code is not None and not free:
                if line.code.row is None:
                    continue
                while (
                    i <= end[0]
                    and (code := self.lines[i].code)
                    and code.rows is line.code.rows
                    and code.row is not None
                ):
                    i += 1
                last = self.lines[i - 1]
                high = end[1] if i > end[0] else len(last.text)
                rows = line.code.rows[line.code.row : last.code.row + 1]
                text = cut_rows(rows, line.code.start + low, last.code.start + high, self.tab_width)
            else:
                prefix = "".join(s.text for s in line.prefix)
                text = (prefix + line.shown).rstrip()
                high = end[1] if at == end[0] else len(line.shown)
                text = text[len(prefix) + low : len(prefix) + high]
                if not free:
                    # Verse is indented with spaces that do not break.
                    text = re.sub("^\u00a0+", lambda m: " " * len(m[0]), text)
            if out:
                out.append("\n" if free or line.cont is None else line.cont)
            out.append(text)
        return "".join(out)

    def block_start(self, i):
        """First line of the block containing a line."""
        block = self.lines[i].block
        while i and self.lines[i - 1].block == block:
            i -= 1
        return i
