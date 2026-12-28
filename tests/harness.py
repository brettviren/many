"""Runs the program in a pseudo-terminal that answers like kitty."""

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

REPLY = b"\x1b[6;20;10t\x1b]10;rgb:dddd/dddd/dddd\x1b\\\x1b]11;rgb:1111/1111/1111\x1b\\"
_STRIP = re.compile(
    rb"\x1b_G([^\x1b]*)\x1b\\|\x1b\]66;([^;]*);([^\x07]*)\x07|\x1b\]8;[^\x1b]*\x1b\\|\x1b\[[<>=][\d;]*u|\x1b\[\?2026[hl]"
)


class Pager:
    def __init__(self, *args, stdin=None, cols=60, rows=12, graphics=False, text_size=False, cwd=None, env=None):
        self.cols, self.rows = cols, rows
        self.graphics = []  # graphics commands received
        self.sized = []  # (metadata, text) received by the text sizing protocol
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
            if data.endswith(b"\x1b"):
                data += os.read(self.fd, 65536)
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
        elif m[2] is not None:
            self.sized.append((m[2].decode(), m[3].decode()))
        return b""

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
