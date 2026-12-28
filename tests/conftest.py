import os

import pytest


@pytest.fixture(autouse=True)
def private_folders(tmp_path, monkeypatch):
    """Keep tests away from the user's configuration, cache and Emacs daemon."""
    for var in ("CONFIG", "CACHE", "STATE"):
        monkeypatch.setenv(f"XDG_{var}_HOME", str(tmp_path / var.lower()))
    # Socket paths are short, so this can not be below tmp_path.
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    for var in ("LESS", "NO_COLOR", "CLICOLOR", "CLICOLOR_FORCE", "PAGER_CONFIG", "SSH_CONNECTION", "LINES", "COLUMNS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setenv("COLORTERM", "truecolor")


@pytest.fixture
def ctx():
    from pager.cache import Cache
    from pager.config import Config
    from pager.context import Context
    from pager.term import Caps

    made = Context(Config(), Cache(), Caps())
    made.cols, made.rows = 60, 24
    return made


@pytest.fixture
def pager(tmp_path):
    from harness import Pager

    started = []

    def start(*args, **kw):
        kw.setdefault("cwd", tmp_path)
        started.append(Pager(*map(str, args), **kw))
        return started[-1]

    yield start
    for p in started:
        p.close()


os.environ.pop("PAGER_CONFIG", None)
