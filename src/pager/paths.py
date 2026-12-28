"""Locations of files, following the XDG base directory conventions."""

import os


def _xdg(var, default):
    value = os.environ.get(var, "")
    base = value if os.path.isabs(value) else os.path.join(os.path.expanduser("~"), default)
    return os.path.join(base, "pager")


def config_dir():
    return _xdg("XDG_CONFIG_HOME", ".config")


def cache_dir():
    return _xdg("XDG_CACHE_HOME", ".cache")


def state_dir():
    return _xdg("XDG_STATE_HOME", ".local/state")


def runtime_dir():
    base = os.environ.get("XDG_RUNTIME_DIR", "")
    if os.path.isabs(base) and os.path.isdir(base):
        return os.path.join(base, "pager")
    return os.path.join(state_dir(), "run")


def private_dir(path):
    """Create a directory that only this user can access."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def package_file(*parts):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts)
