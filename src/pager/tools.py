"""Running external helper programs."""

import os
import shutil
from functools import lru_cache

from .errors import ToolError


@lru_cache(None)
def have(program):
    return shutil.which(program) is not None


def run(command, input=None, timeout=60, cwd=None, env=None):
    """Run a command and return its stdout, raising `ToolError` on failure."""
    import signal
    import subprocess

    name = os.path.basename(command[0])
    if not have(command[0]):
        raise ToolError(f"{name} is not installed")
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env={**os.environ, **env} if env else None,
            start_new_session=True,  # keep terminal signals and /dev/tty away
        )
    except OSError as err:
        raise ToolError(f"{name}: {err.strerror}") from None
    try:
        out, err = proc.communicate(input, timeout)
    except subprocess.TimeoutExpired:
        # Helpers such as mmdc and latexmk have children of their own.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise ToolError(f"{name} took longer than {timeout:g} s") from None
    if proc.returncode:
        log = (err or out).decode("utf-8", "replace").strip()
        last = next((x.strip() for x in log.split("\n") if x.strip()), f"exit status {proc.returncode}")
        raise ToolError(f"{name}: {last}", log)
    return out
