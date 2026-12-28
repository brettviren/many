"""Colour themes: styles by content type for dark and light backgrounds.

A theme is a TOML file.  Styles for an element are looked up in the table for
the content type ("document", "code.python", ...) and then in more general ones.
"""

import os

from . import paths
from .errors import PagerError
from .style import PLAIN, mix, parse_style

# Fallbacks between code tokens, most specific first.
_PARENT = {
    "keyword.type": "keyword",
    "keyword.constant": "constant",
    "keyword.import": "keyword",
    "function.builtin": "function",
    "class": "type",
    "type": "keyword.type",
    "decorator": "function",
    "string.escape": "string",
    "string.regex": "string",
    "string.doc": "string",
    "comment.special": "comment",
    "preproc": "keyword",
    "operator.word": "keyword",
    "variable.builtin": "variable",
    "tag": "keyword",
    "attribute": "variable",
}


def theme_dirs():
    return [os.path.join(paths.config_dir(), "themes"), paths.package_file("themes")]


def available():
    """Map of theme name to file, the user's taking precedence."""
    found = {}
    for folder in theme_dirs():
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.endswith(".toml"):
                found.setdefault(name[:-5], os.path.join(folder, name))
    return found


def _read(name, seen=()):
    import tomllib

    path = available().get(name)
    if path is None or name in seen:
        raise PagerError(f"unknown theme {name!r}; available: {', '.join(available())}")
    try:
        with open(path, "rb") as fp:
            data = tomllib.load(fp)
    except tomllib.TOMLDecodeError as err:
        raise PagerError(f"{path}: {err}") from None
    parent = data.get("inherit")
    return _overlay(_read(parent, (*seen, name)), data) if parent else data


def _overlay(base, top):
    out = dict(base)
    for key, value in top.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            value = _overlay(out[key], value)
        out[key] = value
    return out


class Theme:
    def __init__(self, name, variant, background=None, color=True):
        data = _read(name)
        self.name = name
        self.variant = variant
        self.color = color
        table = _overlay(data.get("common", {}), data.get(variant, {}))
        self.palette = dict(table.get("palette", {}))
        # Shades relative to the real background suit any terminal colours.
        ground = background or ("#1c1c1c" if variant == "dark" else "#ffffff")
        toward = "#ffffff" if variant == "dark" else "#000000"
        for key, amount in (("shade1", 0.05), ("shade2", 0.12), ("shade3", 0.25), ("shade4", 0.45)):
            self.palette.setdefault(key, mix(ground, toward, amount))
        self.palette.setdefault("ground", ground)
        self._document = table.get("document", {})
        self._code = table.get("code", {})
        self._cache = {}

    def _parse(self, spec):
        try:
            return parse_style(spec, self.palette)
        except ValueError as err:
            raise PagerError(f"theme {self.name}: {err}") from None

    def document(self, element):
        style = self._cache.get(element)
        if style is None:
            spec = self._document.get(element)
            if spec is None and "." in element:
                style = self.document(element.rpartition(".")[0])
            else:
                style = self._parse(spec or "")
            self._cache[element] = style
        return style

    def code(self, lang, token):
        key = (lang, token)
        style = self._cache.get(key)
        if style is None:
            style = PLAIN
            special = self._code.get(lang or "", {})
            special = special if isinstance(special, dict) else {}
            name = token
            while name:
                spec = special.get(name, self._code.get(name))
                if isinstance(spec, str):
                    style = self._parse(spec)
                    break
                name = _PARENT.get(name)
            self._cache[key] = style
        return style
