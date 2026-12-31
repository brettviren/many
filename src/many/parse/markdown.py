"""Markdown to `Document` using markdown-it."""

import re

from ..doc import (
    ADMONITIONS,
    Code,
    Document,
    Heading,
    Item,
    List,
    Para,
    Quote,
    Rule,
    Run,
    Table,
    image_blocks,
    link_urls,
    plain,
)

_ALERT = re.compile(r"\s*\[!(\w+)\]\s*", re.I)
_MARKS = {"strong": "bold", "em": "italic", "s": "strike"}
_HTML_MARKS = {
    "b": "bold", "strong": "bold", "i": "italic", "em": "italic", "u": "underline", "ins": "underline",
    "s": "strike", "del": "strike", "sub": "sub", "sup": "sup", "kbd": "kbd", "code": "code", "tt": "code",
}  # fmt: skip


def _engine():
    from markdown_it import MarkdownIt
    from mdit_py_plugins.deflist import deflist_plugin
    from mdit_py_plugins.dollarmath import dollarmath_plugin
    from mdit_py_plugins.footnote import footnote_plugin
    from mdit_py_plugins.front_matter import front_matter_plugin

    md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
    front_matter_plugin(md)
    footnote_plugin(md)
    deflist_plugin(md)
    dollarmath_plugin(md, allow_space=False, allow_digits=False, double_inline=True)
    return md


def parse(text, folder="."):
    reader = _Reader(folder, text)
    tokens = _engine().parse(text)
    blocks = reader.blocks(_Cursor(tokens), None)
    return Document(blocks, reader.title)


class _Cursor:
    def __init__(self, tokens):
        self.tokens = tokens
        self.at = 0

    def next(self):
        if self.at >= len(self.tokens):
            return None
        self.at += 1
        return self.tokens[self.at - 1]


class _Reader:
    def __init__(self, folder, text=""):
        self.folder = folder
        self.text = text
        self.title = None

    def blocks(self, cur, end):
        """Read blocks up to the token of type `end`."""
        out = []
        while (tok := cur.next()) is not None and tok.type != end:
            made = self.block(tok, cur)
            for block in made:
                if block.src is None and tok.map:
                    block.src = tok.map[0]
            out += made
        return out

    def block(self, tok, cur):
        kind = tok.type
        if kind == "heading_open":
            runs = self.inline(cur.next())
            cur.next()
            if self.title is None:
                self.title = plain(runs)
            return [Heading(int(tok.tag[1]), runs)]
        if kind == "paragraph_open":
            inline = cur.next()
            cur.next()
            return self.paragraph(self.inline(inline))
        if kind in ("fence", "code_block"):
            words = tok.info.strip().split(None, 1)
            lang = words[0].strip("{}").lstrip(".") if words else None
            title = re.search(r'title="([^"]*)"', tok.info)
            return [Code(tok.content.rstrip("\n"), lang, title and title[1])]
        if kind in ("math_block", "math_block_label", "amsmath"):
            return [Code(tok.content.strip("\n"), "math")]
        if kind == "blockquote_open":
            return [self.quote(self.blocks(cur, "blockquote_close"))]
        if kind in ("bullet_list_open", "ordered_list_open"):
            return [self.list(tok, cur)]
        if kind == "dl_open":
            return [self.definitions(cur)]
        if kind == "table_open":
            return [self.table(tok, cur)]
        if kind == "hr":
            return [Rule()]
        if kind == "html_block":
            return self.html(tok.content)
        if kind == "front_matter":
            return self.front_matter(tok.content)
        if kind == "footnote_block_open":
            return [Rule(), *self.blocks(cur, "footnote_block_close")]
        if kind == "footnote_open":
            label = tok.meta.get("label") or str(tok.meta["id"] + 1)
            body = self.blocks(cur, "footnote_close")
            return [List([Item(body, term=[Run(f"[{label}]", ("footnote",))])], tight=True)]
        if kind == "inline":
            return self.paragraph(self.inline(tok))
        return []

    def paragraph(self, runs):
        """A paragraph holding only images becomes image blocks."""
        return image_blocks(runs) or [Para(runs)]

    def quote(self, blocks):
        first = blocks[0] if blocks else None
        if isinstance(first, Para) and first.runs:
            m = _ALERT.match(first.runs[0].text)
            kind = m and ADMONITIONS.get(m[1].lower())
            if kind:
                rest = first.runs[0].text[m.end() :]
                runs = ([Run(rest, first.runs[0].roles)] if rest else []) + first.runs[1:]
                while runs and not runs[0].text.strip():
                    runs = runs[1:]
                blocks = ([Para(runs)] if runs else []) + blocks[1:]
                return Quote(blocks, kind, m[1].capitalize())
        return Quote(blocks, "quote")

    def list(self, tok, cur):
        end = tok.type.replace("open", "close")
        items, tight = [], True
        while (item := cur.next()) is not None and item.type != end:
            start = cur.at
            body = self.blocks(cur, "list_item_close")
            # markdown-it marks the paragraphs of tight lists as hidden.
            tight &= all(
                t.hidden for t in cur.tokens[start : cur.at] if t.type == "paragraph_open" and t.level == item.level + 1
            )
            check = None
            if body and isinstance(body[0], Para) and body[0].runs:
                run = body[0].runs[0]
                m = re.match(r"\[([ xX])\]\s+", run.text)
                if m:
                    check = "todo" if m[1] == " " else "done"
                    body[0].runs[0] = run._replace(text=run.text[m.end() :])
            items.append(Item(body, check, src=item.map and item.map[0]))
        start = int(tok.attrGet("start") or 1) if tok.type.startswith("ordered") else None
        return List(items, start, tight)

    def definitions(self, cur):
        items = []
        while (tok := cur.next()) is not None and tok.type != "dl_close":
            if tok.type == "dt_open":
                items.append(Item([], term=self.inline(cur.next())))
            elif tok.type == "dd_open" and items:
                items[-1].blocks += self.blocks(cur, "dd_close")
        return List(items, tight=True)

    def table_source(self, tok):
        """The lines of a table, without the marks of the blocks that hold it."""
        import textwrap

        first, last = tok.map
        lines = re.sub(r"\r\n?", "\n", self.text).split("\n")[first:last]
        if tok.level:
            lines[0] = re.sub(
                r"^((?:\s*>)*\s*)(?:(?:[-+*]|\d+[.)])\s+)+", lambda m: m[1] + " " * len(m[0][len(m[1]) :]), lines[0]
            )
            while all(re.match(r"\s*>", x) for x in lines):
                lines = [re.sub(r"^\s*> ?", "", x) for x in lines]
        return textwrap.dedent("\n".join(lines)).strip("\n")

    def table(self, tok, cur):
        head, rows, aligns = [], [], []
        in_head = False
        source = self.table_source(tok)
        while (tok := cur.next()) is not None and tok.type != "table_close":
            if tok.type in ("thead_open", "thead_close"):
                in_head = tok.type == "thead_open"
            elif tok.type == "tr_open":
                (head if in_head else rows).append([])
            elif tok.type in ("th_open", "td_open"):
                if in_head:
                    aligns.append((tok.attrGet("style") or "").rpartition(":")[2] or None)
                (head if in_head else rows)[-1].append(self.inline(cur.next()))
        return Table(head, rows, aligns, source=source)

    def front_matter(self, text):
        out = []
        m = re.search(r"^title:\s*(.+)$", text, re.M)
        if m:
            self.title = m[1].strip().strip("\"'")
            out.append(Heading(0, [Run(self.title)]))
            text = (text[: m.start()] + text[m.end() :].removeprefix("\n")).strip("\n")
        if text.strip():
            out.append(Code(text, "yaml", role="metadata"))
        return out

    def image_path(self, src):
        """Path of an image, or its URL if the document has one, or None if `src` is a URL."""
        import os
        from urllib.parse import unquote

        from ..remote import is_remote, resolve

        if is_remote(self.folder):
            url = resolve(self.folder, src)
            return url if is_remote(url) else None
        if src.startswith("file://"):
            src = src[7:]
        elif re.match(r"[a-zA-Z][\w+.-]*:", src):
            return None
        return os.path.normpath(os.path.join(self.folder, unquote(src.partition("#")[0])))

    def image(self, src, alt, roles, href):
        path = self.image_path(src)
        if path is None:
            return Run(alt, (*roles, "image"), href or src, src)
        return Run(alt, (*roles, "image"), href or src, path)

    def inline(self, tok):
        out, roles, hrefs = [], [], []
        for t in tok.children or ():
            kind = t.type
            href = hrefs[-1] if hrefs else None
            if kind == "text":
                if href:
                    out.append(Run(t.content, tuple(roles), href))
                elif t.content:
                    out += link_urls(t.content, tuple(roles))
            elif kind == "softbreak":
                out.append(Run(" ", tuple(roles), href))
            elif kind == "hardbreak":
                out.append(Run("\n", tuple(roles), href))
            elif kind == "code_inline":
                out.append(Run(t.content, (*roles, "code"), href))
            elif kind in ("math_inline", "math_inline_double"):
                out.append(Run(t.content, (*roles, "math")))
            elif kind == "link_open":
                hrefs.append(t.attrGet("href") or "")
                roles.append("link")
            elif kind == "link_close":
                hrefs.pop()
                roles.remove("link")
            elif kind == "image":
                out.append(self.image(t.attrGet("src") or "", t.content, tuple(roles), href))
            elif kind == "footnote_ref":
                label = t.meta.get("label") or str(t.meta["id"] + 1)
                out.append(Run(f"[{label}]", (*roles, "footnote")))
            elif kind == "html_inline":
                self.html_inline(t.content, out, roles, href)
            elif kind.endswith("_open") and kind[:-5] in _MARKS:
                roles.append(_MARKS[kind[:-5]])
            elif kind.endswith("_close") and _MARKS.get(kind[:-6]) in roles:
                roles.remove(_MARKS[kind[:-6]])
        return out

    def html_inline(self, text, out, roles, href):
        m = re.match(r"<(/?)([a-zA-Z][\w-]*)([^>]*)>", text)
        if not m:
            return
        name = m[2].lower()
        if name == "br":
            out.append(Run("\n", tuple(roles)))
        elif name == "img":
            attrs = dict(re.findall(r"([\w-]+)\s*=\s*[\"']([^\"']*)", m[3]))
            out.append(self.image(attrs.get("src", ""), attrs.get("alt", ""), tuple(roles), href))
        elif name in _HTML_MARKS:
            role = _HTML_MARKS[name]
            if not m[1]:
                roles.append(role)
            elif role in roles:
                roles.remove(role)

    def html(self, text):
        from .html import parse_fragment

        return parse_fragment(text, self)
