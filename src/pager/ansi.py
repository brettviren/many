"""Interpret SGR colour, OSC 8 links and overstrikes in terminal output text.

Every other escape sequence is dropped, so content can not control the terminal.
"""

import re

from .lines import Span
from .style import (
    BOLD,
    CURLY,
    DIM,
    DUNDERLINE,
    ITALIC,
    PLAIN,
    REVERSE,
    STRIKE,
    UNDERLINE,
    Style,
)
from .width import clean

_ESCAPE = re.compile(
    "\x1b\\[([0-9:;<=>?]*)[ -/]*([@-~])"  # CSI
    "|\x1b\\]([^\x07\x1b]*)(?:\x07|\x1b\\\\)"  # OSC
    "|\x1b[PX^_][^\x1b]*(?:\x1b\\\\)?"  # DCS, SOS, PM, APC
    "|\x1b[ -/]*[0-~]"
)
_OVERSTRIKE = re.compile("(.)\x08(.)(?:\x08\\2)*", re.S)

_ON = {1: BOLD, 2: DIM, 3: ITALIC, 4: UNDERLINE, 7: REVERSE, 9: STRIKE, 21: DUNDERLINE}
_UL = UNDERLINE | DUNDERLINE | CURLY
_OFF = {22: BOLD | DIM, 23: ITALIC, 24: _UL, 27: REVERSE, 29: STRIKE}


def looks_ansi(text):
    return "\x1b[" in text or "\x1b]8;" in text or "\x08" in text


def apply_sgr(params, style):
    """Return `style` as modified by the parameters of one SGR sequence."""
    if params in ("", "0"):
        return style._replace(fg=None, bg=None, attrs=0)
    fg, bg, attrs = style.fg, style.bg, style.attrs
    items = params.split(";")
    i = 0
    while i < len(items):
        sub = items[i].split(":")
        i += 1
        try:
            code = int(sub[0] or 0)
        except ValueError:
            continue
        if code == 0:
            fg = bg = None
            attrs = 0
        elif code == 4 and len(sub) > 1:
            attrs &= ~_UL
            attrs |= {"0": 0, "2": DUNDERLINE, "3": CURLY}.get(sub[1], UNDERLINE)
        elif code in _ON:
            attrs |= _ON[code]
        elif code in _OFF:
            attrs &= ~_OFF[code]
        elif 30 <= code <= 37:
            fg = code - 30
        elif 90 <= code <= 97:
            fg = code - 82
        elif code == 39:
            fg = None
        elif 40 <= code <= 47:
            bg = code - 40
        elif 100 <= code <= 107:
            bg = code - 92
        elif code == 49:
            bg = None
        elif code in (38, 48, 58):
            if len(sub) > 1:
                args = [a for a in sub[1:] if a]
            else:
                args = items[i : i + (2 if items[i : i + 1] == ["5"] else 4)]
                i += len(args)
            try:
                nums = [min(int(a), 255) for a in args]
            except ValueError:
                continue
            color = None
            if nums[:1] == [5] and len(nums) > 1:
                color = nums[1]
            elif nums[:1] == [2] and len(nums) > 3:
                color = "#%02x%02x%02x" % tuple(nums[-3:])
            if code == 38:
                fg = color
            elif code == 48:
                bg = color
    return Style(fg, bg, attrs, style.link, style.shift)


def _overstrike(text, style, out):
    pos = 0
    for m in _OVERSTRIKE.finditer(text):
        if m.start() > pos:
            out.append(Span(clean(text[pos : m.start()]), style))
        a, b = m[1], m[2]
        if a == b:
            char, attr = a, BOLD
        elif a == "_":
            char, attr = b, UNDERLINE
        elif b == "_":
            char, attr = a, UNDERLINE
        else:
            char, attr = b, 0
        new = style._replace(attrs=style.attrs | attr)
        char = clean(char)
        if out and out[-1].style == new:
            out[-1] = Span(out[-1].text + char, new)
        else:
            out.append(Span(char, new))
        pos = m.end()
    if pos < len(text):
        out.append(Span(clean(text[pos:]), style))


def parse_line(text, style=PLAIN):
    """Return ``(spans, style)`` with the style in effect at the end of line."""
    out = []

    def emit(part):
        if "\x08" in part:
            _overstrike(part, style, out)
        elif part:
            out.append(Span(clean(part), style))

    if "\x1b" not in text:
        emit(text)
        return out, style
    pos = 0
    for m in _ESCAPE.finditer(text):
        emit(text[pos : m.start()])
        pos = m.end()
        if m[2] == "m" and m[1][:1] not in "<=>?" or m[2] == "m" and not m[1]:
            style = apply_sgr(m[1], style)
        elif m[3] is not None and m[3].startswith("8;"):
            url = m[3].split(";", 2)[-1]
            style = style._replace(link=clean(url) or None)
    emit(text[pos:])
    return out, style


def end_style(text, style=PLAIN):
    """Style in effect after `text`, avoiding a full parse where possible."""
    at = text.rfind("\x1b[")
    if at < 0:
        return style
    if text.startswith(("\x1b[m", "\x1b[0m"), at) and "\x1b]8;" not in text:
        return PLAIN if style.link is None else Style(link=style.link)
    return parse_line(text, style)[1]


def strip(text):
    """Plain text of `text` with escapes and overstrikes removed."""
    return "".join(s.text for s in parse_line(text)[0])
