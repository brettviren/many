"""Runs the program in a pseudo-terminal that answers like kitty."""

import base64
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time

import pyte

REPLY = b"\x1b[?5522;2$y\x1b[6;20;10t\x1b]10;rgb:dddd/dddd/dddd\x1b\\\x1b]11;rgb:1111/1111/1111\x1b\\"
_STRIP = re.compile(
    rb"\x1b_G([^\x1b]*)\x1b\\|\x1b\]66;([^;]*);([^\x07]*)\x07|\x1b\]8;[^\x1b]*\x1b\\|\x1b\[[<>=][\d;]*u|\x1b\]52;([pc]);([^\x1b]*)\x1b\\|\x1b\]5522;([^;\x1b]*);?([^\x1b]*)\x1b\\|\x1b\[\?5522\$p|\x1b\[\?2026[hl]|\x1b\[2J"
)

_PARTIAL = re.compile(rb"\x1b(?:[\]_][^\x07\x1b]*\x1b?|\[[\d;?$]*)?\Z")


class Pager:
    def __init__(self, *args, stdin=None, cols=60, rows=12, graphics=False, text_size=False, cwd=None, env=None):
        self.cols, self.rows = cols, rows
        self.copy_status = b"DONE"
        self.graphics = []  # graphics commands received
        self.images = {}  # image number to the places where it shows
        self.errors = []  # uses of images that the terminal does not have
        self.sized = []  # (metadata, text) received by the text sizing protocol
        self.copied = {}  # selection, p or c, to the text put there
        self.data = {}  # the same for data, as (MIME type, bytes)
        self.data_to = self.held = None
        self.raw = b""
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.answer = (graphics, text_size)
        master, slave = pty.openpty()
        self.fd = master
        self.resize(cols, rows)

        def child():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        self.proc = subprocess.Popen(
            [sys.executable, "-m", "pager", *args],
            stdin=slave if stdin is None else stdin, stdout=slave, stderr=slave,
            preexec_fn=child, cwd=cwd, env={**os.environ, **(env or {})},
        )  # fmt: skip
        os.close(slave)

    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.screen.resize(rows, cols)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("4H", rows, cols, cols * 10, rows * 20))

    def pump(self, wait=0.05):
        """Process output until there is none for a while."""
        while select.select([self.fd], [], [], wait)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            self.raw += data
            data = (self.held or b"") + data
            partial = _PARTIAL.search(data)
            self.held = data[partial.start() :] if partial else None
            data = data[: partial.start()] if partial else data
            if b"\x1b[c" in data:
                graphics, text_size = self.answer
                reply = REPLY + (b"\x1b_Gi=31;OK\x1b\\" if graphics else b"")
                reply += b"\x1b[1;1R" + (b"\x1b[1;3R" if text_size else b"\x1b[1;1R") + b"\x1b[?62c"
                os.write(self.fd, reply)
            self.stream.feed(_STRIP.sub(self.take, data))
        return True

    def take(self, m):
        if m[1] is not None:
            self.graphics.append(m[1].partition(b";")[0].decode())
            self.image_command(dict(x.split("=") for x in self.graphics[-1].split(",")))
        elif m[2] is not None:
            self.sized.append((m[2].decode(), m[3].decode()))
        elif m[4] is not None:
            self.copied[m[4].decode()] = base64.b64decode(m[5]).decode()
        elif m[6] is not None:
            self.data_command(dict(x.split("=", 1) for x in m[6].decode().split(":")), m[7])
        elif m[0] == b"\x1b[2J":
            self.images.clear()  # as kitty does
            return m[0]
        return b""

    def data_command(self, args, payload):
        """Take a packet of OSC 5522, answering at the end."""
        if args["type"] == "write":
            self.data_to = "p" if args.get("loc") == "primary" else "c"
            self.data[self.data_to] = None, b""
        elif args["type"] == "wdata" and "mime" in args:
            mime = base64.b64decode(args["mime"]).decode()
            self.data[self.data_to] = mime, self.data[self.data_to][1] + payload
        elif args["type"] == "wdata":
            mime, payload = self.data[self.data_to]
            self.data[self.data_to] = mime, base64.b64decode(payload, validate=True)
            os.write(self.fd, b"\x1b]5522;type=write:status=" + self.copy_status + b"\x1b\\")

    def image_command(self, args):
        """Keep the images that kitty would."""
        action, ident = args.get("a"), args.get("i")
        if action == "t":
            self.images[ident] = set()
        elif action == "p":
            if ident in self.images:
                self.images[ident].add(args["p"])
            else:
                self.errors.append(f"no image {ident}")
        elif action == "d" and args["d"] == "I":
            self.images.pop(ident, None)
        elif action == "d":
            self.images.get(ident, set()).discard(args["p"])

    @property
    def visible(self):
        """Number of images on the screen."""
        return sum(len(places) for places in self.images.values())

    def wait(self, test, timeout=10):
        """Wait until text or a predicate holds on the screen."""
        check = test if callable(test) else lambda p: test in p.text
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            alive = self.pump()
            if check(self):
                return self
            if not alive:
                break
        raise AssertionError(f"timed out waiting for {test!r}; screen:\n{self.text}")

    def press(self, *keys):
        for key in keys:
            os.write(self.fd, key.encode() if isinstance(key, str) else key)
            self.pump()
        return self

    def mouse(self, *events):
        """Send mouse events: (button, column, row) with M for down or m for up."""
        return self.press(*(f"\x1b[<{button};{col + 1};{row + 1}{kind}" for kind, button, col, row in events))

    def drag(self, start, *others):
        """Drag with the left button between (column, row) cells."""
        moves = [("M", 32, *cell) for cell in others]
        return self.mouse(("M", 0, *start), *moves, ("m", 0, *others[-1]))

    def cell(self, text):
        """The (column, row) of text on the screen."""
        row = next(n for n, line in enumerate(self.lines) if text in line)
        return self.lines[row].index(text), row

    @property
    def lines(self):
        return [x.rstrip() for x in self.screen.display]

    @property
    def text(self):
        return "\n".join(self.lines)

    @property
    def status(self):
        return self.lines[-1]

    def finish(self, timeout=10):
        end = time.monotonic() + timeout
        while self.proc.poll() is None and time.monotonic() < end:
            self.pump()
        self.pump()
        return self.proc.wait(1)

    def close(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGKILL)
            self.proc.wait()
        os.close(self.fd)
