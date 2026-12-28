"""A private Emacs daemon, shared by all pager processes of one user."""

import json
import os
import time

from . import paths
from .errors import ToolError

_INIT = paths.package_file("elisp", "pager-init.el")


def version_key():
    """Changes whenever our elisp does, so old daemons are not reused."""
    from hashlib import sha256

    with open(_INIT, "rb") as fp:
        return sha256(fp.read()).hexdigest()[:12]


def _quote(value):
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return str(value)


def socket_folder():
    return paths.private_dir(paths.runtime_dir())


def daemons():
    """Socket paths of daemons that answer, oldest versions included."""
    found = []
    for name in sorted(os.listdir(socket_folder())):
        path = os.path.join(socket_folder(), name)
        if name.startswith("emacs-") and not name.endswith((".lock", ".log")):
            if _alive(path):
                found.append(path)
    return found


def _alive(path):
    """Whether something listens on a socket.  Stale ones are removed."""
    import socket

    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        try:
            s.connect(path)
            return True
        except (ConnectionRefusedError, FileNotFoundError):
            try:
                os.unlink(path)
            except OSError:
                pass
            return False
        except OSError:
            return True  # exists, but is busy


class Client:
    def __init__(self, cfg):
        self.cfg = cfg
        self.socket = os.path.join(socket_folder(), "emacs-" + version_key())

    def running(self):
        return _alive(self.socket)

    def start(self):
        """Start the daemon unless it runs, returning whether it was started."""
        import fcntl

        from .tools import run

        if self.running():
            return False
        # Several pagers may want the first daemon at the same time.
        with open(self.socket + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.running():
                return False
            command = [self.cfg["emacs.command"], "-Q", f"--daemon={self.socket}", "-l", _INIT]
            command += ["--eval", f"(setq pager-idle-timeout {int(self.cfg['emacs.idle_timeout'])})"]
            # A daemon holding our output pipes open would keep us waiting.
            script = 'log=$1; shift; "$@" >"$log" 2>&1 </dev/null || { tail -n 3 "$log" >&2; exit 1; }'
            run(["sh", "-c", script, "sh", self.socket + ".log", *command], timeout=60, cwd="/", env={"TERM": "dumb"})
        if not self.running():
            raise ToolError("emacs started but does not answer")
        return True

    def eval(self, form):
        from .tools import run

        return run(["emacsclient", "-s", self.socket, "-e", form], timeout=self.cfg["emacs.timeout"])

    def call(self, function, text, *args):
        """Call an elisp function with input text, returning its output file."""
        import tempfile

        self.start()
        with tempfile.TemporaryDirectory(prefix="pager-emacs-") as folder:
            src, dst = os.path.join(folder, "in"), os.path.join(folder, "out")
            with open(src, "w", encoding="utf-8", errors="replace", newline="") as fp:
                fp.write(text)
            self.eval(f"({function} {' '.join(_quote(a) for a in (src, dst, *args))})")
            with open(dst, "rb") as fp:
                return fp.read()

    def highlight(self, text, lang):
        lines = json.loads(self.call("pager-highlight", text, lang))
        want = text.count("\n") + 1
        return lines[:want] + [[]] * (want - len(lines))

    def export(self, text, backend, out, folder):
        data = self.call("pager-export", text, backend, folder)
        with open(out, "wb") as fp:
            fp.write(data)


def stop(cfg):
    """Stop every daemon of this user, returning how many there were."""
    from .tools import run

    found = daemons()
    for path in found:
        try:
            run(["emacsclient", "-s", path, "-e", "(pager-quit)"], timeout=10)
        except ToolError:
            pass  # it may exit before it replies
    end = time.monotonic() + 10
    while any(_alive(path) for path in found):
        if time.monotonic() > end:
            raise ToolError("the Emacs daemon did not exit")
        time.sleep(0.02)
    return len(found)
