"""The pandoc JSON syntax tree to `Document`."""

import os
import re

from ..doc import (
    ADMONITIONS,
    Code,
    Document,
    Heading,
    Image,
    Item,
    Lines,
    List,
    Para,
    Quote,
    Rule,
    Run,
    Table,
    image_blocks,
    plain,
)

_ROLES = {
    "Emph": "italic", "Strong": "bold", "Strikeout": "strike", "Superscript": "sup", "Subscript": "sub",
    "Underline": "underline", "SmallCaps": None,
}  # fmt: skip
# Classes that Emacs gives to spans when it exports org to HTML.
_SPAN_ROLES = {
    "underline": ["underline"], "todo": ["todo"], "done": ["done"], "tag": ["tag"], "timestamp": ["timestamp"],
    "smallcaps": [], "kbd": ["kbd"], "mark": ["search"],
}  # fmt: skip
_ALIGN = {"AlignLeft": "left", "AlignRight": "right", "AlignCenter": "center"}


def _language(classes):
    """Language of a code block from its classes, in pandoc's or org's style."""
    for name in classes:
        if name.startswith("src-"):
            return name[4:]
    return classes[0] if classes and classes[0] not in ("src", "example") else None


def _holds_table(part):
    """Whether there is a table anywhere in a part of the tree."""
    if isinstance(part, dict):
        return part.get("t") == "Table" or _holds_table(part.get("c"))
    return isinstance(part, list) and any(map(_holds_table, part))


def _stacks(rows):
    """Whether rows without a header put things above or beside each other, rather than list data."""
    return len(rows) == 1 or all(sum(not all(map(_is_blank, blocks)) for _, blocks, _ in row) <= 1 for row in rows)


def _pixels(image):
    """The ``(width, height)`` that an image element asks for, each None if not known."""
    found = dict(image[0][2])
    sizes = [re.fullmatch(r"\s*(\d+)(?:px)?\s*", found.get(n, "")) for n in ("width", "height")]
    return [int(m[1]) if m else None for m in sizes]


def _is_spacer(image):
    """Whether an image is too thin to see, as those that move or track things."""
    return any(size is not None and size <= 1 for size in _pixels(image))


def _indent(items):
    """Columns of space that a table cell makes if it holds only a spacer, else 0."""
    if len(items) != 1 or items[0]["t"] not in ("Plain", "Para"):
        return 0
    inner = [x for x in items[0]["c"] if x["t"] not in ("Space", "SoftBreak")]
    if len(inner) != 1 or inner[0]["t"] != "Image" or not _is_spacer(inner[0]["c"]):
        return 0
    return (_pixels(inner[0]["c"])[0] or 0) // 10  # about the width of a character


def _is_blank(block):
    return isinstance(block, Para) and not any(r.text.strip() or r.image for r in block.runs)


def _trimmed(block):
    """A block without the line breaks at its ends, which only make space."""
    if isinstance(block, Para):
        runs = block.runs = list(block.runs)
        for at, strip in ((0, str.lstrip), (-1, str.rstrip)):
            while runs and not runs[at].image:
                runs[at] = runs[at]._replace(text=strip(runs[at].text, " \n"))
                if runs[at].text:
                    break
                del runs[at]
    return block


def _unrolled(row):
    """Blocks for a row of a table that serves layout.

    The row has the ``(columns, blocks, tree)`` of each cell.
    """
    cells = [found for _, blocks, _ in row if (found := [_trimmed(b) for b in blocks if not _is_blank(b)])]
    if len(cells) > 1 and all(len(c) == 1 and isinstance(c[0], Para) for c in cells):
        runs = []
        for (para,) in cells:
            runs += ([Run("  ")] if runs else []) + para.runs
        out = [Para(runs)]
    else:
        out = [b for blocks in cells for b in blocks]
    indent = _indent(row[0][2]) if row else 0
    return [Quote(out, "plain", indent=indent)] if indent and out else out


def _cell_runs(blocks):
    """Text for the blocks in a cell of a `Table`, which holds only runs."""
    out = []

    def add(runs):
        if runs:
            out.extend([Run("\n"), *runs] if out else runs)

    for block in blocks:
        if isinstance(block, List):
            for n, item in enumerate(block.items):
                mark = "• " if block.start is None else f"{block.start + n}. "
                body = _cell_runs(item.blocks)
                add([*item.term, *([Run(": "), *body] if body else [])] if item.term else [Run(mark), *body])
        elif isinstance(block, Quote):
            add(_cell_runs(block.blocks))
        elif isinstance(block, Code):
            add([Run(block.text, ("code",))])
        elif isinstance(block, Image):
            add([Run(block.alt or "", ("image",), block.path, block.path)])
        else:
            add(getattr(block, "runs", None))
    return out


def parse(tree, folder="."):
    return _Reader(folder).read(tree)


class _Reader:
    def __init__(self, folder):
        self.folder = folder
        self.notes = []
        self.in_layout = False  # inside of a table that serves layout

    def read(self, tree):
        meta = tree.get("meta", {})
        head = []
        title = self.meta_runs(meta.get("title"))
        if title:
            head.append(Heading(0, title))
        if subtitle := self.meta_runs(meta.get("subtitle")):
            head.append(Para(subtitle, "subtitle"))
        info = [r for r in (self.meta_runs(meta.get(k)) for k in ("author", "date")) if r]
        if info:
            runs = info[0]
            for more in info[1:]:
                runs = [*runs, Run(" · "), *more]
            head.append(Para(runs, "meta"))
        body = self.blocks(tree["blocks"])
        if title and body and isinstance(body[0], Heading) and plain(body[0].runs) == plain(title):
            body = body[1:]  # HTML has its title in the page as well
        if self.notes:
            body.append(Rule())
            for n, note in enumerate(self.notes, 1):
                body.append(List([Item(self.blocks(note), term=[Run(f"[{n}]", ("footnote",))])], tight=True))
        if not title:
            title = next((b.runs for b in body if isinstance(b, Heading)), None)
        return Document(head + body, plain(title) if title else None)

    def meta_runs(self, value):
        if not value:
            return []
        kind, content = value["t"], value.get("c")
        if kind == "MetaInlines":
            return self.inlines(content)
        if kind == "MetaString":
            return [Run(content)]
        if kind == "MetaBlocks":
            return [r for b in self.blocks(content) for r in getattr(b, "runs", ())]
        if kind == "MetaList":
            out = []
            for item in content:
                out += ([Run(", ")] if out else []) + self.meta_runs(item)
            return out
        return []

    def blocks(self, items):
        return [b for item in items for b in self.block(item["t"], item.get("c"))]

    def block(self, kind, c):
        if kind in ("Para", "Plain"):
            runs = self.inlines(c)
            return image_blocks(runs) or ([Para(runs)] if runs else [])
        if kind == "Header":
            return [Heading(c[0], self.inlines(c[2]))]
        if kind == "CodeBlock":
            return [Code(c[1], _language(c[0][1]))]
        if kind == "RawBlock":
            return [] if c[0] == "html" else [Code(c[1], c[0])]
        if kind == "BlockQuote":
            return [Quote(self.blocks(c), "quote")]
        if kind == "BulletList":
            return [self.list(c, None)]
        if kind == "OrderedList":
            return [self.list(c[1], c[0][0])]
        if kind == "DefinitionList":
            return [
                List(
                    [Item(self.blocks([b for d in defs for b in d]), term=self.inlines(t)) for t, defs in c], tight=True
                )
            ]
        if kind == "HorizontalRule":
            return [Rule()]
        if kind == "LineBlock":
            runs = []
            for line in c:
                runs += ([Run("\n")] if runs else []) + self.inlines(line)
            return [Lines(runs)]
        if kind == "Div":
            return self.div(c)
        if kind == "Figure":
            inner = self.blocks(c[2])
            caption = [r for b in self.blocks(c[1][1]) for r in getattr(b, "runs", ())]
            for block in inner:
                if isinstance(block, Image | Table | Code) and caption:
                    block.caption = plain(caption) if isinstance(block, Code) else caption
            return inner
        if kind == "Table":
            return self.table(c)
        return []

    def div(self, c):
        classes = c[0][1]
        body = self.blocks(c[1])
        for name in classes:
            kind = ADMONITIONS.get(name.lower())
            if kind:
                title = name.capitalize()
                if body and isinstance(body[0], Para) and plain(body[0].runs).lower() == name.lower():
                    body = body[1:]
                return [Quote(body, kind, title)]
        return body

    def list(self, items, start):
        out, tight = [], True
        for item in items:
            tight &= all(b["t"] != "Para" for b in item)
            body, check = self.blocks(item), None
            if body and isinstance(body[0], Para) and body[0].runs and body[0].runs[0].text[:1] in ("☐", "☒"):
                first = body[0].runs[0]
                check = "todo" if first.text[0] == "☐" else "done"
                body[0].runs[0] = first._replace(text=first.text[1:].lstrip())
            out.append(Item(body, check))
        return List(out, start, tight)

    def table(self, c):
        """Blocks for a table, which is a `Table` unless it only serves layout."""
        _, caption, specs, head, bodies, foot = c
        rows = [r for b in bodies for r in b[2] + b[3]] + foot[1]
        layout = _holds_table(c[3:])
        outer, self.in_layout = self.in_layout, self.in_layout or layout
        head, body = ([[(x[3], self.blocks(x[4]), x[4]) for x in r[1]] for r in part] for part in (head[1], rows))
        self.in_layout = outer
        layout = layout or (outer and not head and _stacks(body))
        text = [r for b in self.blocks(caption[1]) for r in getattr(b, "runs", ())]
        if layout:
            return ([Para(text)] if text else []) + [b for row in head + body for b in _unrolled(row)]

        def cells(rows):
            return [[x for span, blocks, _ in r for x in [_cell_runs(blocks), *[[]] * (span - 1)]] for r in rows]

        return [Table(cells(head), cells(body), [_ALIGN.get(s[0]["t"]) for s in specs], text or None)]

    def inlines(self, items, roles=(), href=None):
        out = []

        def add(text, *more):
            if out and out[-1][1:] == ((*roles, *more), href, None):
                out[-1] = out[-1]._replace(text=out[-1].text + text)
            else:
                out.append(Run(text, (*roles, *more), href))

        for item in items:
            kind, c = item["t"], item.get("c")
            if kind == "Str":
                add(c)
            elif kind in ("Space", "SoftBreak"):
                add(" ")
            elif kind == "LineBreak":
                add("\n")
            elif kind in _ROLES:
                role = _ROLES[kind]
                out += self.inlines(c, (*roles, role) if role else roles, href)
            elif kind == "Code":
                add(c[1], "code")
            elif kind == "Math":
                add(c[1].strip(), "math")
            elif kind == "Quoted":
                left, right = "‘’" if c[0]["t"] == "SingleQuote" else "“”"
                add(left)
                out += self.inlines(c[1], roles, href)
                add(right)
            elif kind == "Link":
                out += self.inlines(c[1], (*roles, "link"), c[2][0])
            elif kind == "Image" and _is_spacer(c):
                pass
            elif kind == "Image":
                out.append(self.image(plain(self.inlines(c[1])), c[2][0], roles, href))
            elif kind == "Note":
                self.notes.append(c)
                add(f"[{len(self.notes)}]", "footnote")
            elif kind == "Span":
                more = [r for name in c[0][1] for r in _SPAN_ROLES.get(name, ())]
                out += self.inlines(c[1], (*roles, *more), href)
            elif kind == "Cite":
                out += self.inlines(c[1], roles, href)
            elif kind == "RawInline" and c[0] != "html":
                add(c[1], "code")
        return out

    def image(self, alt, src, roles, href):
        from urllib.parse import unquote

        from ..remote import is_remote, resolve

        if is_remote(self.folder):
            url = resolve(self.folder, src)
            return Run(alt, (*roles, "image"), href or url, url)
        if src.startswith("file://"):
            src = src[7:]
        if re.match(r"[a-zA-Z][\w+.-]*:", src):
            return Run(alt, (*roles, "image"), href or src, src)
        path = os.path.normpath(os.path.join(self.folder, unquote(src)))
        return Run(alt, (*roles, "image"), href or src, path)
