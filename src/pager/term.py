"""The terminal: capabilities, raw mode, key input and escape sequences."""

import base64
import os
import re
import select
import time
from collections import namedtuple

from .lines import scaled_chunks
from .style import luminance, sgr
from .width import clusters, cut, text_width

ST = "\x1b\\"

# Report buttons, the wheel and dragging, with coordinates as decimal numbers.
MOUSE_ON = "\x1b[?1002h\x1b[?1006h"
MOUSE_OFF = "\x1b[?1006l\x1b[?1002l"


class Caps:
    """What the terminal can do and looks like."""

    def __init__(self):
        self.graphics = False
        self.file_transfer = False  # it can read image files itself
        self.text_size = False
        self.clipboard = False  # it takes data of any type, by OSC 5522
        self.background = None
        self.foreground = None
        self.cell = (10, 20)

    @property
    def variant(self):
        if self.background:
            return "dark" if luminance(self.background) < 0.5 else "light"
        # Some terminals describe their colours as "foreground;background".
        last = os.environ.get("COLORFGBG", "").rpartition(";")[2]
        return "light" if last in ("7", "15") else "dark"


def color_mode(cfg, force=None):
    """Return "truecolor", "256" or "none".

    `force` is the choice made on the command line, if any.
    """
    env = os.environ
    term = env.get("TERM", "")
    want = force or cfg["color"]
    if want == "never":
        return "none"
    if want == "auto":
        if env.get("NO_COLOR") or env.get("CLICOLOR") == "0" or term in ("dumb", ""):
            if env.get("CLICOLOR_FORCE", "0") == "0":
                return "none"
    if env.get("COLORTERM") in ("truecolor", "24bit") or re.search("kitty|ghostty|wezterm|direct", term):
        return "truecolor"
    return "256"


def window_size(fd):
    """Return ``(cols, rows, cell size or None)``."""
    import fcntl
    import struct
    import termios

    try:
        rows, cols, w, h = struct.unpack("4H", fcntl.ioctl(fd, termios.TIOCGWINSZ, bytes(8)))
    except OSError:
        rows = cols = w = h = 0
    cols = cols or int(os.environ.get("COLUMNS") or 80)
    rows = rows or int(os.environ.get("LINES") or 24)
    cell = (w // cols, h // rows) if w >= cols and h >= rows else None
    return cols, rows, cell


class Terminal:
    def __init__(self, fd_in, fd_out):
        self.fd_in = fd_in
        self.fd_out = fd_out
        self.saved = None
        self.pending = b""
        self.asked = None

    def write(self, text):
        data = text.encode("utf-8", "replace")
        while data:
            try:
                data = data[os.write(self.fd_out, data) :]
            except BlockingIOError:
                select.select([], [self.fd_out], [])

    def raw(self):
        import termios
        import tty

        if self.saved is None:
            self.saved = termios.tcgetattr(self.fd_in)
        tty.setraw(self.fd_in, termios.TCSADRAIN)
        mode = termios.tcgetattr(self.fd_in)
        mode[1] |= termios.OPOST | termios.ONLCR
        termios.tcsetattr(self.fd_in, termios.TCSADRAIN, mode)

    def cooked(self):
        import termios

        if self.saved is not None:
            termios.tcsetattr(self.fd_in, termios.TCSADRAIN, self.saved)
            self.saved = None

    # Capabilities.  The question is sent early and the answer collected later
    # so that the program can get on with other work meanwhile.

    def ask(self, probe_file=None):
        """Ask the terminal about itself.  Needs raw mode."""
        parts = [
            "\x1b[16t",  # cell size
            "\x1b]10;?\x1b\\\x1b]11;?\x1b\\",
            "\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\",
        ]
        if probe_file:
            name = base64.b64encode(os.fsencode(probe_file)).decode()
            parts.append(f"\x1b_Gi=32,s=1,v=1,a=q,t=f,f=24;{name}\x1b\\")
        # Where text sizing works this writes a space that is two cells wide.
        parts.append("\x1b7\r\x1b[6n\x1b]66;w=2; \x07\x1b[6n\x1b[?5522$p\r\x1b[K\x1b8")
        parts.append("\x1b[c")  # every terminal answers this
        self.asked = time.monotonic()
        self.write("".join(parts))

    def answer(self, cfg):
        """Collect the reply to `ask` into a `Caps`."""
        caps = Caps()
        if self.asked is not None:
            data, end = b"", self.asked + cfg["terminal.timeout"]
            done = re.compile(rb"\x1b\[\?[\d;]*c")
            while not done.search(data):
                left = end - time.monotonic()
                if left <= 0 or not select.select([self.fd_in], [], [], left)[0]:
                    break
                got = os.read(self.fd_in, 4096)
                if not got:
                    break
                data += got
            self.pending += _read_answers(data, caps)
            self.asked = None
        size = window_size(self.fd_out)[2]
        if size:
            caps.cell = size
        for name in ("graphics", "text_size"):
            choice = cfg[f"terminal.{name}"]
            if choice != "auto":
                setattr(caps, name, choice == "on")
        return caps

    # Input

    def read_keys(self):
        """Read the input that is available as a list of key names."""
        data = self.pending
        self.pending = b""
        if not data:
            data = os.read(self.fd_in, 65536)
            if not data:
                raise EOFError
        # An escape sequence may arrive in pieces.
        while _partial(data) and select.select([self.fd_in], [], [], 0.03)[0]:
            more = os.read(self.fd_in, 65536)
            if not more:
                break
            data += more
        return decode_keys(data)


def _hex_color(text):
    m = re.match(r"rgba?:([\da-fA-F]+)/([\da-fA-F]+)/([\da-fA-F]+)", text)
    if not m:
        return None
    return "#" + "".join("%02x" % round(int(c, 16) * 255 / (16 ** len(c) - 1)) for c in m.groups())


def _read_answers(data, caps):
    """Fill `caps` from a reply and return the bytes that were not part of it."""
    columns = []

    def take(m):
        text = m[0].decode("latin-1")
        if text.startswith("\x1b]10;"):
            caps.foreground = _hex_color(text[5:])
        elif text.startswith("\x1b]11;"):
            caps.background = _hex_color(text[5:])
        elif text.startswith("\x1b_G"):
            if "i=31" in text and ";OK" in text:
                caps.graphics = True
            if "i=32" in text and ";OK" in text:
                caps.file_transfer = True
        elif text.endswith("$y"):
            caps.clipboard = text[8:-2] in ("1", "2", "3")
        elif text.endswith("t"):
            _, h, w = (text[2:-1].split(";") + ["0", "0"])[:3]
            if int(h) and int(w):
                caps.cell = (int(w), int(h))
        elif text.endswith("R"):
            columns.append(int(text[2:-1].split(";")[1]))
        return b""

    rest = re.sub(
        rb"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b_G[^\x1b]*\x1b\\|\x1b\[6;\d+;\d+t|\x1b\[\d+;\d+R|\x1b\[\?5522;\d+\$y|\x1b\[\?[\d;]*c",
        take,
        data,
    )
    caps.text_size = len(columns) == 2 and columns[1] - columns[0] == 2
    return rest


_PARTIAL = re.compile(rb"\x1b(?:\[[\d;:<=>?]*|O|[\]_P][^\x07\x1b]*)?\Z")


def _partial(data):
    if _PARTIAL.search(data):
        return True
    try:
        data[-4:].decode()
    except UnicodeDecodeError as err:
        return "end of data" in err.reason
    return False


# A mouse event at a cell counted from 0.  `button` is 0 for the left one, 64 and
# 65 for the wheel.  `action` is "press", "drag" or "release".
Mouse = namedtuple("Mouse", "button action col row")

# The outcome of `copy_data`, such as DONE or EPERM.
CopyReply = namedtuple("CopyReply", "status")

_KEY = re.compile(
    r"\x1b\[<(?P<button>\d+);(?P<col>\d+);(?P<row>\d+)(?P<up>[Mm])"
    r"|\x1b\[M[\s\S]{3}"  # the old mouse encoding, of terminals that lack the other
    r"|\x1b\[(?P<args>[\d;:<=>?]*)(?P<csi>[A-Za-z~])"
    r"|\x1bO(?P<ss3>[A-Za-z])"
    r"|\x1b\]5522;[^\x07\x1b]*?status=(?P<status>\w+)[^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b(?:[\]_P][^\x07\x1b]*)(?:\x07|\x1b\\)"
    r"|(?P<char>[\s\S])"
)
_FINAL = {
    "A": "<up>", "B": "<down>", "C": "<right>", "D": "<left>", "H": "<home>", "F": "<end>",
    "P": "<f1>", "Q": "<f2>", "R": "<f3>", "S": "<f4>", "Z": "S-TAB",
}  # fmt: skip
_TILDE = {
    1: "<home>", 2: "<insert>", 3: "<delete>", 4: "<end>", 5: "<prior>", 6: "<next>", 7: "<home>", 8: "<end>",
    11: "<f1>", 12: "<f2>", 13: "<f3>", 14: "<f4>", 15: "<f5>", 17: "<f6>", 18: "<f7>", 19: "<f8>",
    20: "<f9>", 21: "<f10>", 23: "<f11>", 24: "<f12>",
}  # fmt: skip
_SPECIAL = {9: "TAB", 13: "RET", 27: "ESC", 32: "SPC", 127: "DEL", 57414: "RET", 57419: "<up>", 57420: "<down>",
            57421: "<prior>", 57422: "<next>", 57423: "<home>", 57424: "<end>", 57417: "<left>", 57418: "<right>"}  # fmt: skip


def _named(code):
    return _SPECIAL.get(code) or (chr(code) if code < 57344 or code > 63743 else "")


def _control(c):
    n = ord(c)
    if n in (9, 13, 27, 127, 32):
        return _SPECIAL[n]
    if n == 0:
        return "C-SPC"
    if n < 27:
        return "C-" + chr(n + 96)
    if n < 32:
        return "C-" + chr(n + 64)
    return c


def _with_mods(name, bits, special):
    out = ""
    if bits & 4:
        out += "C-"
    if bits & 2 or bits & 32:
        out += "M-"
    if bits & 1 and special:
        out += "S-"
    if bits & 8:
        out += "s-"
    return out + name


def decode_keys(data):
    """Turn terminal input into Emacs-style key names such as C-x and <up>.

    Mouse events are among them as `Mouse` objects, and `CopyReply` ones.
    """
    text = data.decode("utf-8", "replace")
    keys = []
    at = 0
    while at < len(text):
        if text[at] == "\x1b" and at + 1 < len(text) and text[at + 1] not in "[O]_P\x1b":
            keys.append("M-" + _control(text[at + 1]))
            at += 2
            continue
        m = _KEY.match(text, at)
        at = m.end()
        if m["char"]:
            keys.append(_control(m["char"]))
            continue
        if m["status"]:
            keys.append(CopyReply(m["status"]))
            continue
        if m["button"]:
            bits = int(m["button"])
            action = "release" if m["up"] == "m" else "drag" if bits & 32 else "press"
            keys.append(Mouse(bits & ~0b111100, action, int(m["col"]) - 1, int(m["row"]) - 1))
            continue
        final = m["ss3"] or m["csi"]
        if not final:
            continue
        args = [a.split(":") for a in (m["args"] or "").split(";")]
        if args[0][0][:1] in tuple("<=>?") and args[0][0]:
            continue

        def number(i, default, args=args):
            try:
                return int(args[i][0])
            except (IndexError, ValueError):
                return default

        bits = number(1, 1) - 1
        if len(args) > 1 and len(args[1]) > 1 and args[1][1] == "3":
            continue  # key release
        if final == "u":
            code = number(0, 0)
            name = _named(code)
            special = code in _SPECIAL
            if bits & 1 and not special:
                shifted = args[0][1] if len(args[0]) > 1 and args[0][1] else None
                name = chr(int(shifted)) if shifted else name.upper()
        elif final == "~":
            name, special = _TILDE.get(number(0, 0), ""), True
        else:
            name, special = _FINAL.get(final, ""), True
        if name:
            keys.append(_with_mods(name, bits & ~0xC0, special))
    return keys


# Output


def _merged(spans):
    """Join neighbouring spans of the same style."""
    held, style = "", None
    for text, now in spans:
        if now == style:
            held += text
            continue
        if held:
            yield held, style
        held, style = text, now
    if held:
        yield held, style


def encode(spans, mode, scale=None):
    """Escape sequences and text that draw styled spans."""
    out = []
    for text, style in _merged(spans):
        if not text:
            continue
        codes = sgr(style, mode)
        link = style.link if style.link and ":" in style.link and style.link[0] != "#" else None
        if link:
            out.append(f"\x1b]8;;{link}\x1b\\")
        if codes:
            out.append(codes)
        if scale:
            s, n, d = scale
            frac = f":n={n}:d={d}:v=1" if n != d else ""
            for part, w, _ in scaled_chunks(text, scale):
                width = f":w={w}" if w else ""
                out.append(f"\x1b]66;s={s}{width}{frac};{part}\x07")
        elif style.shift:
            v = 0 if style.shift > 0 else 1
            for at in range(0, len(text), 14):
                part = text[at : at + 14]
                w = -(-text_width(part) // 2)
                out.append(f"\x1b]66;w={w}:n=1:d=2:v={v};{part}\x07")
        else:
            out.append(text)
        if codes:
            out.append("\x1b[m")
        if link:
            out.append("\x1b]8;;\x1b\\")
    return "".join(out)


def cells(spans, scale=None):
    """Width of spans as drawn by `encode`."""
    total = 0
    for text, style in spans:
        if scale:
            total += sum(c for _, _, c in scaled_chunks(text, scale))
        elif style.shift:
            total += sum(-(-text_width(text[a : a + 14]) // 2) for a in range(0, len(text), 14))
        else:
            total += text_width(text)
    return total


def character_at(spans, col, scale=None):
    """The ``(start, end)`` offsets of the character that `encode` draws at a column.

    Both are the length of the text when the column is after it.
    """
    at = 0
    for text, style in _merged(spans):
        if scale:
            parts = [(part, wide) for part, _, wide in scaled_chunks(text, scale)]
        elif style.shift:
            parts = [(p := text[a : a + 14], -(-text_width(p) // 2)) for a in range(0, len(text), 14)]
        else:
            parts = [(text, text_width(text))]
        for part, wide in parts:
            if col < wide:
                before, after = cut(part, col * text_width(part) // wide)
                return at + len(before), at + len(before) + len(next(clusters(after))[0])
            col -= wide
            at += len(part)
    return at, at


def copy_text(text, where):
    """Set the primary selection, the clipboard or both, by OSC 52."""
    data = base64.b64encode(text.encode("utf-8", "replace")).decode()
    return "".join(f"\x1b]52;{place};{data}{ST}" for place in _PLACES[where])


_PLACES = {"primary": "p", "clipboard": "c", "both": "pc"}


def copy_data(mime, data, where):
    """As `copy_text`, for data of any type and by kitty's OSC 5522."""

    def b64(data):
        return base64.b64encode(data).decode()

    kind = b64(mime.encode())
    # Up to 4096 bytes each, and a multiple of 3 so that only the last is padded.
    parts = [b64(data[at : at + 4095]) for at in range(0, len(data), 4095)]
    body = [f"\x1b]5522;type=wdata:mime={kind};{part}{ST}" for part in parts]
    if mime == "image/svg+xml":
        # Its source is text, which is what an editor can paste.
        body.append(f"\x1b]5522;type=walias:mime={kind};{b64(b'text/plain')}{ST}")
    body.append(f"\x1b]5522;type=wdata{ST}")
    starts = {"p": "type=write:loc=primary", "c": "type=write"}
    return "".join(f"\x1b]5522;{starts[place]}{ST}" + "".join(body) for place in _PLACES[where])


def transmit_image(ident, path, by_file):
    """Send a PNG to the terminal without showing it."""
    if by_file:
        name = base64.b64encode(os.fsencode(path)).decode()
        return f"\x1b_Ga=t,q=2,f=100,t=f,i={ident};{name}\x1b\\"
    with open(path, "rb") as fp:
        data = base64.b64encode(fp.read()).decode()
    out = []
    for at in range(0, len(data), 4096):
        more = int(at + 4096 < len(data))
        head = f"a=t,q=2,f=100,t=d,i={ident},m={more}" if at == 0 else f"m={more},q=2"
        out.append(f"\x1b_G{head};{data[at : at + 4096]}\x1b\\")
    return "".join(out)


def place_image(ident, place, cols, crop=None):
    """Show an image at the cursor.  `crop` is the ``(y, height)`` to show."""
    area = f",y={crop[0]},h={crop[1]}" if crop else ""
    return f"\x1b_Ga=p,q=2,C=1,z=-1,i={ident},p={place},c={cols}{area}\x1b\\"


def remove_place(ident, place):
    return f"\x1b_Ga=d,d=i,q=2,i={ident},p={place}\x1b\\"


def remove_image(ident):
    return f"\x1b_Ga=d,d=I,q=2,i={ident}\x1b\\"
