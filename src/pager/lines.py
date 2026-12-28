"""The display model: a rendered view is a sequence of `Line` objects.

Content occupies `spans`.  Decoration such as indentation, bullets and quote
bars goes in `prefix`, which search ignores.  A line is one terminal row unless
it holds scaled text, an image or text that wraps at paint time.
"""

from collections import namedtuple
from functools import lru_cache

from .style import PLAIN
from .width import clusters, cut, text_width

Span = namedtuple("Span", "text style")

# Text scale: each character is drawn in `s` by `s` cells at n/d of that size.
Scale = namedtuple("Scale", "s n d")


class Line:
    __slots__ = ("spans", "prefix", "cont", "scale", "image", "block", "fill", "width", "wrap", "_text")

    def __init__(self, spans=(), prefix=(), cont=None, scale=None, image=None, block=0, fill=None, width=0, wrap=False):
        self.spans = spans
        self.prefix = prefix
        # How this line continues the one before it: None when it does not,
        # otherwise the text that the line break replaced.
        self.cont = cont
        self.scale = scale
        self.image = image
        self.block = block
        self.fill = fill  # style that pads the content out to `width` cells
        self.width = width
        self.wrap = wrap
        self._text = None

    @property
    def text(self):
        if self._text is None:
            self._text = "".join([s[0] for s in self.spans])
        return self._text

    @property
    def height(self):
        if self.image is not None:
            return self.image.rows
        return self.scale.s if self.scale else 1


def parse_scale(factor):
    """Find the `Scale` nearest to a magnification, or None for normal text."""
    if factor <= 1.05:
        return None
    factor = min(factor, 7)
    s = int(-(-factor // 1))
    best = min(
        ((n, d) for d in range(1, 16) for n in range(1, min(d, 7) + 1)),
        key=lambda nd: (abs(factor - s * nd[0] / nd[1]), nd[1]),
    )
    return Scale(s, *best)


@lru_cache(512)
def scaled_chunks(text, scale):
    """Split text for the sizing protocol into ``(text, w, cells)``.

    `w` is the width given to the protocol; zero lets the terminal decide.
    Widths are whole cells, so a chunk may end in a gap.  The split is chosen
    to have few of them and to put them between words, where they do not show.
    """
    s, n, d = scale
    if n == d:
        return ((text, 0, s * text_width(text)),)
    limit = 7 // n * d  # the protocol allows w up to 7
    parts = list(clusters(text))
    # best[i] is the least cost of splitting the first i clusters, and where
    # the last chunk begins.
    best = [(0.0, 0)]
    for end in range(1, len(parts) + 1):
        inside = end < len(parts) and not parts[end - 1][0].isspace()
        options, cols = [], 0
        for start in range(end - 1, -1, -1):
            cols += parts[start][1]
            if cols > limit and start < end - 1:
                break
            gap = -(-cols * n // d) * d / n - cols
            # Glyphs fall a little short of the exact width, in proportion to
            # the chunk, so a long word looks best in several short chunks.
            options.append((best[start][0] + (8 * gap + 0.1 * cols * cols if inside else gap), start))
        best.append(min(options))
    out, end = [], len(parts)
    while end:
        start = best[end][1]
        w = -(-sum(p[1] for p in parts[start:end]) * n // d)
        out.append(("".join(p[0] for p in parts[start:end]), w, s * w))
        end = start
    return tuple(reversed(out))


def scaled_width(text, scale):
    return sum(cells for _, _, cells in scaled_chunks(text, scale))


def spans_width(spans):
    return sum(text_width(s[0]) for s in spans)


def split_rows(spans, width):
    """Break spans into rows of at most `width` cells, ignoring words."""
    rows, row, used = [], [], 0
    for text, style in spans:
        while text:
            room = width - used
            if room > 0 and len(text) <= room and text.isascii():
                row.append(Span(text, style))
                used += len(text)
                break
            head, tail = cut(text, room)
            if head:
                row.append(Span(head, style))
                used += text_width(head)
            elif not row:  # a cluster wider than the row: force progress
                head, tail = text[0], text[1:]
                row.append(Span(head, style))
            text = tail
            if text:
                rows.append(row)
                row, used = [], 0
    rows.append(row)
    return rows


def expand_tabs(spans, size=8):
    if not any("\t" in s[0] for s in spans):
        return spans
    out, col = [], 0
    for text, style in spans:
        parts = text.split("\t")
        buf = parts[0]
        col += text_width(parts[0])
        for part in parts[1:]:
            pad = size - col % size
            buf += " " * pad + part
            col += pad + text_width(part)
        out.append(Span(buf, style))
    return out


def highlight_spans(spans, ranges):
    """Overlay ``(start, end, style)`` ranges of character offsets on spans."""
    if not ranges:
        return spans
    out, pos = [], 0
    ranges = sorted(ranges, key=lambda r: r[:2])
    for text, style in spans:
        end = pos + len(text)
        at = pos
        for lo, hi, hl in ranges:
            lo, hi = max(lo, at), min(hi, end)
            if lo >= hi:
                continue
            if lo > at:
                out.append(Span(text[at - pos : lo - pos], style))
            out.append(Span(text[lo - pos : hi - pos], style.over(hl)))
            at = hi
        if at < end or not text:
            out.append(Span(text[at - pos :], style))
        pos = end
    return out


def blank():
    return Line([Span("", PLAIN)])
