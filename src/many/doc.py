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
    """`source` is the markup of an org source block, if it came from one."""

    __slots__ = fields = ("text", "lang", "caption", "role", "source")


class Quote(Block):
    """`kind` is "quote", an admonition such as "note", or "plain".

    The last has no decoration, only an `indent` in columns if that is given.
    """

    __slots__ = fields = ("blocks", "kind", "title", "indent")


class Item(Block):
    """A list item.  `check` is None, "todo", "done" or "partial".

    `refs` holds links to the markers of a footnote.
    """

    __slots__ = fields = ("blocks", "check", "term", "refs")


class List(Block):
    __slots__ = fields = ("items", "start", "tight")


class Table(Block):
    """`head` and `rows` hold rows of cells, each cell a list of runs.

    `source` is the markup of the table, if known.
    """

    __slots__ = fields = ("head", "rows", "aligns", "caption", "source")

    def csv(self):
        """The text of the cells as comma-separated values."""
        import csv
        import io

        rows = [[plain(cell) for cell in row] for row in (*self.head, *self.rows)]
        columns = max(map(len, rows), default=0)
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(row + [""] * (columns - len(row)) for row in rows)
        return out.getvalue().removesuffix("\n")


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
        link_footnotes(blocks)


# Links between footnotes and their markers are "#fn>LABEL>N" and "#fnref>LABEL>N"
# for the Nth marker.  Each kind leads to where the other one is.
NOTE, NOTE_REF = "#fn>", "#fnref>"


def link_footnotes(blocks):
    """Link footnote markers to the footnotes and these back to their markers."""
    notes, markers = {}, []

    def scan(runs):
        for n, run in enumerate(runs or ()):
            # An empty link is that of a marker with its footnote right behind.
            if "footnote" in run.roles and run.href != "" and not (run.href or "").startswith(NOTE):
                markers.append((runs, n))

    def walk(blocks):
        for block in blocks:
            if isinstance(block, Heading):
                scan(block.runs)
            elif isinstance(block, Para | Lines):
                scan(block.runs)
            elif isinstance(block, Quote):
                walk(block.blocks)
            elif isinstance(block, Table):
                for row in (*block.head, *block.rows):
                    for cell in row:
                        scan(cell)
                scan(block.caption)
            elif isinstance(block, Image):
                scan(block.caption)
            elif isinstance(block, List):
                for item in block.items:
                    if item.term and item.term[0].roles == ("footnote",):
                        notes.setdefault(item.term[0].text, item)
                    else:
                        scan(item.term)
                    walk(item.blocks)

    walk(blocks)
    for runs, n in markers:
        label = runs[n].text
        note = notes.get(label)
        if note is None:
            continue
        note.refs = note.refs or []
        place = f"{label}>{len(note.refs) + 1}"
        runs[n] = runs[n]._replace(href=NOTE + place)
        note.refs.append(NOTE_REF + place)
        note.term[0] = note.term[0]._replace(href=note.refs[0])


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
