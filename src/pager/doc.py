"""The document model shared by all markup parsers.

A `Document` holds blocks.  Text within blocks is a flat list of `Run`, each
with a tuple of roles such as "bold" that a theme turns into a style.
"""

import re
from collections import namedtuple

Run = namedtuple("Run", "text roles href image", defaults=((), None, None))


class Block:
    __slots__ = ("src",)
    fields = ()

    def __init__(self, *args, src=None, **kw):
        self.src = src
        for name, value in zip(self.fields, args, strict=False):
            setattr(self, name, value)
        for name in self.fields[len(args) :]:
            setattr(self, name, kw.pop(name, None))
        if kw:
            raise TypeError(f"{type(self).__name__}: unexpected {sorted(kw)}")

    def __repr__(self):
        body = ", ".join(f"{n}={getattr(self, n)!r}" for n in self.fields if getattr(self, n) is not None)
        return f"{type(self).__name__}({body})"


class Heading(Block):
    """Level 0 is the document title.  `extra` holds runs set apart, eg tags."""

    __slots__ = fields = ("level", "runs", "extra")


class Para(Block):
    """`role` names a theme element for the whole paragraph."""

    __slots__ = fields = ("runs", "role")


class Code(Block):
    __slots__ = fields = ("text", "lang", "caption", "role")


class Quote(Block):
    """`kind` is "quote" or an admonition such as "note"."""

    __slots__ = fields = ("blocks", "kind", "title")


class Item(Block):
    """A list item.  `check` is None, "todo", "done" or "partial"."""

    __slots__ = fields = ("blocks", "check", "term")


class List(Block):
    __slots__ = fields = ("items", "start", "tight")


class Table(Block):
    """`head` and `rows` hold rows of cells, each cell a list of runs."""

    __slots__ = fields = ("head", "rows", "aligns", "caption")


class Image(Block):
    """`path` is a local file.  `page` selects a PDF page, counting from 1."""

    __slots__ = fields = ("path", "alt", "caption", "page", "size", "text", "role")


class Rule(Block):
    __slots__ = fields = ()


class Lines(Block):
    """Runs whose line breaks are kept, as in verse."""

    __slots__ = fields = ("runs", "role")


class Document:
    def __init__(self, blocks, title=None):
        self.blocks = blocks
        self.title = title


ADMONITIONS = {
    "note": "note", "info": "note", "tip": "tip", "hint": "tip", "success": "tip", "important": "important",
    "warning": "warning", "attention": "warning", "caution": "caution", "danger": "caution", "error": "caution",
}  # fmt: skip

_URL = re.compile(r"\bhttps?://[^\s<>\"'`\]]+[^\s<>\"'`\].,;:!?)]")


def link_urls(text, roles=()):
    """Split text into runs, turning bare URLs into links."""
    if "://" not in text:
        return [Run(text, roles)]
    out, pos = [], 0
    for m in _URL.finditer(text):
        if m.start() > pos:
            out.append(Run(text[pos : m.start()], roles))
        out.append(Run(m[0], (*roles, "link"), m[0]))
        pos = m.end()
    if pos < len(text):
        out.append(Run(text[pos:], roles))
    return out


def image_blocks(runs):
    """Blocks for a paragraph of nothing but local images, else None.

    Remote images stay in their paragraph, as links until downloaded.
    """
    from .remote import is_remote

    shown = [r for r in runs if r.image or r.text.strip()]
    if not shown or any(not r.image or is_remote(r.image) for r in shown):
        return None
    return [Image(r.image, alt=r.text) for r in shown]


def plain(runs):
    return "".join(r.text for r in runs)
