"""Text styles and their encoding as SGR escape sequences."""

from collections import namedtuple
from functools import lru_cache

BOLD, DIM, ITALIC, UNDERLINE, REVERSE, STRIKE, DUNDERLINE, CURLY = (1 << n for n in range(8))
_ANY_UL = UNDERLINE | DUNDERLINE | CURLY

_ATTRS = {
    "bold": BOLD,
    "dim": DIM,
    "italic": ITALIC,
    "underline": UNDERLINE,
    "reverse": REVERSE,
    "strike": STRIKE,
    "double-underline": DUNDERLINE,
    "curly": CURLY,
}
_ATTR_SGR = (
    (BOLD, "1"),
    (DIM, "2"),
    (ITALIC, "3"),
    (UNDERLINE, "4"),
    (DUNDERLINE, "4:2"),
    (CURLY, "4:3"),
    (REVERSE, "7"),
    (STRIKE, "9"),
)
ANSI_NAMES = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")

# fg, bg: None, "#rrggbb" or a palette index.  shift: 1 superscript, -1 subscript.
_Style = namedtuple("_Style", "fg bg attrs link shift", defaults=(None, None, 0, None, 0))


class Style(_Style):
    __slots__ = ()

    def over(self, other):
        """Return this style with anything set in `other` taking precedence."""
        return _merge(self, other)

    def linked(self, url):
        return self._replace(link=url)


@lru_cache(4096)
def _merge(a, b):
    if b == PLAIN:
        return a
    attrs = a.attrs | b.attrs
    if b.attrs & _ANY_UL:
        attrs = (a.attrs & ~_ANY_UL) | b.attrs
    return Style(
        a.fg if b.fg is None else b.fg,
        a.bg if b.bg is None else b.bg,
        attrs,
        b.link or a.link,
        b.shift or a.shift,
    )


PLAIN = Style()


def parse_color(word):
    """Parse one colour word, returning None if it is not a colour."""
    if word.startswith("#") and len(word) in (4, 7):
        try:
            int(word[1:], 16)
        except ValueError:
            return None
        if len(word) == 4:
            word = "#" + "".join(c * 2 for c in word[1:])
        return word.lower()
    if word.isdigit() and int(word) < 256:
        return int(word)
    bright = word.startswith("bright-")
    name = word[7:] if bright else word
    if name in ANSI_NAMES:
        return ANSI_NAMES.index(name) + (8 if bright else 0)
    return None


def parse_style(spec, palette=None):
    """Parse a style such as ``"bold #ffaa00 on blue"``.

    Colour words may also name an entry of `palette`.
    """
    fg = bg = None
    attrs = 0
    to_bg = False
    for word in spec.split():
        if word == "on":
            to_bg = True
            continue
        if word in ("none", "default"):
            to_bg = False
            continue
        if word in _ATTRS:
            attrs |= _ATTRS[word]
            continue
        color = parse_color((palette or {}).get(word, word))
        if color is None:
            raise ValueError(f"unknown word {word!r} in style {spec!r}")
        if to_bg:
            bg, to_bg = color, False
        else:
            fg = color
    return Style(fg, bg, attrs)


def rgb(color):
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def luminance(color):
    r, g, b = rgb(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def mix(a, b, t):
    """Blend colour `a` towards `b` by fraction `t`."""
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(rgb(a), rgb(b), strict=True))


@lru_cache(1024)
def _to_256(color):
    r, g, b = rgb(color)
    if max(r, g, b) - min(r, g, b) < 10:
        gray = round((r - 8) / 10)
        if 0 <= gray < 24:
            return 232 + gray

    def level(v):
        return 0 if v < 48 else 1 if v < 115 else (v - 35) // 40

    return 16 + 36 * level(r) + 6 * level(g) + level(b)


def _color_sgr(color, base, mode):
    if isinstance(color, int):
        if color < 8:
            return str(base + color)
        if color < 16:
            return str(base + 60 + color - 8)
        return f"{base + 8};5;{color}"
    if mode == "256":
        return f"{base + 8};5;{_to_256(color)}"
    return "%d;2;%d;%d;%d" % (base + 8, *rgb(color))


@lru_cache(4096)
def sgr(style, mode="truecolor"):
    """Escape sequence selecting `style` from a reset state.

    `mode` is "truecolor", "256" or "none".  The last keeps attributes only.
    """
    codes = [code for bit, code in _ATTR_SGR if style.attrs & bit]
    if mode != "none":
        if style.fg is not None:
            codes.append(_color_sgr(style.fg, 30, mode))
        if style.bg is not None:
            codes.append(_color_sgr(style.bg, 40, mode))
    return f"\x1b[{';'.join(codes)}m" if codes else ""
