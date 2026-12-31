"""Lay out a `Document` as display lines for a given width."""

import os
import re
from functools import partial

from .doc import Heading, Image, Para, Run, plain
from .errors import PagerError
from .images import ImageRef, name_of, probe, read_image, smart_size, to_png
from .lines import Button, CodePlace, Line, Span, blank, parse_scale, scaled_width, spans_width
from .remote import image_urls
from .style import PLAIN
from .view import DocView
from .width import clean, clusters, cut, fit, text_width

COPY_BUTTON = "⧉ copy"
_MIN_TITLE = 8  # cells for a title to share a line with a button
BULLETS = "•◦▪‣"
_SUP = dict(
    zip(
        "0123456789+-=()abcdefghijklmnoprstuvwxyzTN*",
        "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀᴺ*",
        strict=True,
    )
)
_SUB = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", strict=True))
_CHECKS = {"done": "☑ ", "todo": "☐ ", "partial": "◪ "}
_WORDS = re.compile(r"[ \t]+|\n|[^ \t\n]+")


def layout(document, ctx, diagram_mode=None, modes=None):
    """Return a `DocView`.

    `diagram_mode` is "image", "code" or "both".  `modes` overrides it for
    single blocks, by block number.
    """
    return _Layout(ctx, diagram_mode or ctx.cfg["diagram.show"], modes or {}).run(document)


class _Layout:
    def __init__(self, ctx, diagram_mode, modes):
        self.ctx = ctx
        self.cfg = ctx.cfg
        self.style = ctx.theme.document
        self.diagram_mode = diagram_mode
        self.modes = modes
        self.block = 0
        self.scales = [parse_scale(f) for f in self.cfg["document.heading_scale"]]

    def run(self, document):
        cols = self.ctx.cols
        margin = max(0, min(self.cfg["document.margin"], cols // 8))
        width = cols - 2 * margin
        limit = self.cfg["document.max_width"]
        if limit > 0 and width > limit:
            if self.cfg["document.center"]:
                margin = (cols - limit) // 2
            width = limit
        self.wide = cols - 2 * margin  # images may use the whole terminal
        self.margin = margin
        width = max(width, 8)
        lines, headings, pages = [], [], []
        for block in document.blocks:
            made = self.make(block, width)
            if not made:
                continue
            if lines and not (isinstance(block, Para) and block.role in ("subtitle", "meta")):
                gap = blank()
                gap.block = self.block
                lines.append(gap)
            self.block += 1
            if isinstance(block, Heading):
                headings.append((len(lines), block.level, plain(block.runs)))
            if isinstance(block, Image) and block.page:
                pages.append(len(lines))
            for line in made:
                line.block = self.block
            lines += made
        if margin:
            pad = Span(" " * margin, PLAIN)
            for line in lines:
                line.prefix = [pad, *line.prefix]
        return DocView(lines, headings, document.title, pages, self.cfg["tab_width"])

    def make(self, block, width, depth=0):
        return getattr(self, "_" + type(block).__name__.lower())(block, width, depth)

    def nested(self, blocks, width, depth, tight=False):
        out = []
        for block in blocks:
            made = self.make(block, width, depth)
            if out and made and not tight:
                out.append(blank())
            out += made
        return out

    # Text

    def run_style(self, run, base):
        style = base
        for role in run.roles:
            if role == "sup":
                style = style._replace(shift=1)
            elif role == "sub":
                style = style._replace(shift=-1)
            else:
                style = style.over(self.style(role))
        if run.href:
            style = style.linked(clean(run.href))
        return style

    def spans(self, runs, base=PLAIN):
        out = []
        for run in runs:
            style = self.run_style(run, base)
            text = clean(run.text)
            if run.image:
                text = f"[{text or 'image'}]"
            elif "math" in run.roles:
                text = math_text(text)
            if style.shift and not self.ctx.caps.text_size:
                text, style = _shifted(text, style)
            out.append(Span(text, style))
        return out

    def wrap(self, spans, width, measure=text_width):
        """Fill spans into lines of at most `width`, breaking between words."""
        lines, row, used = [], [], 0
        gap = None  # pending white space: a Span
        cont = None

        def end(joiner):
            nonlocal row, used, gap, cont
            lines.append(Line(row or [Span("", PLAIN)], cont=cont))
            row, used, gap, cont = [], 0, None, joiner

        def put(text, style):
            nonlocal used
            if row and row[-1].style == style:
                row[-1] = Span(row[-1].text + text, style)
            else:
                row.append(Span(text, style))
            used += self.cells(text, style, measure)

        for word in _words(spans):
            if word is None:
                end("\n")
                continue
            if word[0].text[0] in " \t":  # not a no-break space, which is part of a word
                gap = Span(" ", word[0].style)
                continue
            size = sum(self.cells(t, s, measure) for t, s in word)
            if used and used + (gap is not None) + size > width:
                end(" " if gap else "")
            if gap and used:
                put(" ", gap.style)
            gap = None
            for text, style in word:
                while used + self.cells(text, style, measure) > width:
                    head, tail = cut(text, max(1, width - used))
                    while head and used + self.cells(head, style, measure) > width and len(head) > 1:
                        head = head[:-1]
                        tail = text[len(head) :]
                    if not head:
                        head, tail = text[0], text[1:]
                    if used and self.cells(text, style, measure) <= width:
                        end("")
                        continue
                    put(head, style)
                    text = tail
                    if not text:
                        break
                    end("")
                if text:
                    put(text, style)
        if row or not lines:
            end(None)
        return lines

    def cells(self, text, style, measure=text_width):
        if style.shift:
            return -(-text_width(text) // 2)
        return measure(text)

    # Blocks

    def _para(self, block, width, depth):
        base = self.style(block.role) if block.role else PLAIN
        pictures = self.remote(block.runs, width)
        if pictures and all(r.image in self.ctx.remote or not r.text.strip() and not r.image for r in block.runs):
            return pictures  # they stand in for the whole text
        return self.wrap(self.spans(block.runs, base), width) + pictures

    def remote(self, runs, width):
        """Downloaded images among those that runs show or link to."""
        if not self.ctx.remote or not self.ctx.caps.graphics:
            return []
        lines = []
        for url in image_urls(runs):
            path = self.ctx.remote.get(url)
            if path is None:
                continue
            try:
                lines += self.picture(path, width, url.rpartition("/")[2])
            except (PagerError, OSError) as err:
                lines += self.wrap([Span(clean(f"⚠ {err}"), self.style("error"))], width)
        return lines

    def add_buttons(self, line, width, buttons):
        """Put buttons at the right end of a line, given their texts and actions."""
        style = self.style("button")
        spans = [Span(" ", PLAIN) if n % 2 else Span(text, style) for text in buttons for n in range(2)][:-1]
        free = width - spans_width([*line.prefix, *line.spans, *spans])
        line.suffix = [Span(" " * max(0, free), PLAIN), *spans]
        line.buttons = buttons
        return line

    def button_line(self, width, room, buttons):
        """A line for buttons above something, within `room` cells.

        `buttons` maps their names to actions.
        """
        texts = [f"⧉ {name}" for name in buttons]
        if sum(len(t) + 1 for t in texts) - 1 > room:
            texts = list(buttons)
        while len(texts) > 1 and sum(len(t) + 1 for t in texts) - 1 > room:
            texts.pop()
        line = self.add_buttons(Line(), width, dict(zip(texts, buttons.values(), strict=False)))
        line.frame = True
        return line

    def section(self, lines):
        """Mark lines as a section, which selections with the mouse stay within."""
        here = object()
        for line in lines:
            if not line.sections:
                line.lead = len(line.prefix)
            line.sections = (*line.sections, here)
        return lines

    def _lines(self, block, width, depth):
        base = self.style(block.role) if block.role else PLAIN
        runs = [r._replace(text=re.sub(r"(?m)^ +", lambda m: "\u00a0" * len(m[0]), r.text)) for r in block.runs]
        return self.section(self.wrap(self.spans(runs, base), width))

    def _heading(self, block, width, depth):
        level = block.level
        base = self.style("title" if level == 0 else f"h{min(level, 6)}")
        scale = self.scales[level] if level < len(self.scales) else None
        if not self.ctx.caps.text_size:
            scale = None
        spans = self.spans(block.runs, base)
        if scale:
            spans = [Span(s.text, s.style._replace(shift=0)) for s in spans]
            lines = self.wrap(spans, width, lambda t: scaled_width(t, scale))
            for line in lines:
                line.scale = scale
        else:
            lines = self.wrap(spans, width)
        if block.extra:
            tags = self.spans(block.extra)
            room = width - (spans_width(tags) + 2)
            last = lines[-1]
            used = sum(scaled_width(s.text, scale) for s in last.spans) if scale else spans_width(last.spans)
            if not scale and used < room:
                last.spans = [*last.spans, Span("  ", PLAIN), *tags]
            else:
                lines.append(Line(tags))
        lines += self.remote(block.runs, width)
        if level == 0 or (level == 1 and not scale):
            lines.append(Line([], [Span(("━" if level == 0 else "─") * width, self.style("rule"))]))
        return lines

    def _rule(self, block, width, depth):
        return [Line([], [Span("─" * width, self.style("rule"))])]

    def _quote(self, block, width, depth):
        if block.kind == "plain":
            indent = min(block.indent or 0, width // 2)
            lines = self.section(self.nested(block.blocks, width - indent, depth))
            for line in lines if indent else ():
                line.prefix = [Span(" " * indent, PLAIN), *line.prefix]
            return lines
        bar = self.style("quote.bar" if block.kind == "quote" else block.kind)
        lines = []
        title = self.spans([Run(block.title)], self.style(block.kind)) if block.title else []
        room = width - 2 - text_width(COPY_BUTTON) - 1
        if self.ctx.mouse and title and room >= _MIN_TITLE:
            lines += self.wrap(title, room)
            self.add_buttons(lines[0], width - 2, {COPY_BUTTON: Button(skip=len(lines))})
        else:
            lines += self.wrap(title, width - 2) if title else []
            if self.ctx.mouse:
                lines.insert(0, self.button_line(width - 2, width - 2, {"copy": Button(skip=len(lines) + 1)}))
        lines += self.nested(block.blocks, width - 2, depth)
        if block.kind == "quote":
            text = self.style("quote")
            for line in lines:
                line.spans = [Span(s.text, text.over(s.style)) for s in line.spans]
        prefix = Span("▌ ", bar._replace(attrs=0))
        for line in self.section(lines):
            line.prefix = [prefix, *line.prefix]
        return lines

    def _list(self, block, width, depth):
        items = block.items
        out = []
        if items and all(i.term for i in items):
            return self.definitions(block, width, depth)
        ordered = block.start is not None
        last = (block.start or 1) + len(items) - 1
        pad = len(str(last)) + 2 if ordered else 2
        for n, item in enumerate(items):
            if item.check:
                kind = {"done": "checkbox.done", "todo": "checkbox.todo"}.get(item.check, "checkbox.partial")
                mark = Span(_CHECKS[item.check], self.style(kind))
                size = 2 if not ordered else pad + 2
                marks = [Span(f"{block.start + n}. ".rjust(pad), self.style("list.number"))] if ordered else []
                marks.append(mark)
            elif ordered:
                marks, size = [Span(f"{block.start + n}. ".rjust(pad), self.style("list.number"))], pad
            else:
                marks, size = [Span(BULLETS[depth % len(BULLETS)] + " ", self.style("list.bullet"))], 2
            lines = self.nested(item.blocks, max(8, width - size), depth + 1, block.tight) or [blank()]
            if item.term:
                lines = self.wrap(self.spans(item.term, self.style("list.term")), width - size) + lines
            self.hang(lines, marks, size)
            if out and not block.tight:
                out.append(blank())
            out += lines
        return out

    def hang(self, lines, marks, size):
        rest = Span(" " * size, PLAIN)
        for i, line in enumerate(lines):
            line.prefix = [*(marks if i == 0 else [rest]), *line.prefix]

    def definitions(self, block, width, depth):
        out = []
        footnotes = all(i.term and i.term[0].roles == ("footnote",) for i in block.items)
        for item in block.items:
            term = self.spans(item.term or [], PLAIN if footnotes else self.style("list.term"))
            if footnotes:
                size = spans_width(term) + 1
                lines = self.nested(self.with_refs(item), max(8, width - size), depth + 1) or [blank()]
                self.hang(lines, [*term, Span(" ", PLAIN)], size)
            else:
                lines = self.wrap(term, width)
                body = self.nested(item.blocks, max(8, width - 4), depth + 1, block.tight)
                self.hang(body, [Span("    ", PLAIN)], 4)
                lines += body
            out += lines
        return out

    def with_refs(self, item):
        """The blocks of a footnote, ending in links back to its markers."""
        if not item.refs or not self.ctx.mouse:
            return item.blocks
        runs = []
        for n, href in enumerate(item.refs, 1):
            runs += [Run(" "), Run(f"↩{n if len(item.refs) > 1 else ''}", ("footnote",), href)]
        if item.blocks and isinstance(item.blocks[-1], Para):
            last = item.blocks[-1]
            return [*item.blocks[:-1], Para([*last.runs, *runs], last.role)]
        return [*item.blocks, Para(runs[1:])]

    def _table(self, block, width, depth):
        rows = [*block.head, *block.rows]
        columns = max((len(r) for r in rows), default=0)
        if not columns:
            return []
        head = self.style("table.header")
        cells = [
            [self.spans(r[c] if c < len(r) else [], head if n < len(block.head) else PLAIN) for c in range(columns)]
            for n, r in enumerate(rows)
        ]
        natural = [
            max(max((self.measure(x) for x in _split_breaks(r[c])), default=0) for r in cells) for c in range(columns)
        ]
        natural = [max(1, n) for n in natural]
        smallest = [max((1, *(self.measure(w) for r in cells for w in _words(r[c]) if w))) for c in range(columns)]
        sizes = _share(natural, smallest, width - 3 * columns - 1)
        aligns = list(block.aligns or ()) + [None] * columns
        border = self.style("table.border")

        def rule(left, mid, right):
            return Line([], [Span(left + mid.join("─" * (s + 2) for s in sizes) + right, border)])

        out = [rule("┌", "┬", "┐")]
        bar = Span("│", border)
        for n, row in enumerate(cells):
            wrapped = [self.wrap(cell, size) for cell, size in zip(row, sizes, strict=True)]
            for at in range(max(len(w) for w in wrapped)):
                spans = [bar]
                for col, lines in enumerate(wrapped):
                    content = lines[at].spans if at < len(lines) else []
                    room = sizes[col] - self.measure(content)
                    left = {"right": room, "center": room // 2}.get(aligns[col], 0)
                    spans += [Span(" " * (left + 1), PLAIN), *content, Span(" " * (room - left + 1), PLAIN), bar]
                out.append(Line(spans))
            if block.head and n == len(block.head) - 1:
                out.append(rule("├", "┼", "┤"))
        out.append(rule("└", "┴", "┘"))
        if self.ctx.mouse:
            buttons = {"csv": Button(clean(block.csv()))}
            if block.source:
                buttons["src"] = Button(clean(block.source))
            out.insert(0, self.button_line(sum(sizes) + 3 * columns + 1, width, buttons))
        whole = object()
        for line in out:
            line.table = whole
        if block.caption:
            out += self.wrap(self.spans(block.caption, self.style("caption")), width)
        return out + self.remote([run for row in rows for cell in row for run in cell], width)

    def measure(self, spans):
        return sum(self.cells(t, s) for t, s in spans)

    # Code, diagrams and images

    def _code(self, block, width, depth):
        from . import diagrams

        if block.role == "metadata" and not self.cfg["document.show_metadata"]:
            return []
        engine = diagrams.engine_of(self.cfg, block.lang)
        if engine is None:
            return self.code(block, width)
        mode = self.modes.get(self.block + 1, self.diagram_mode)
        if mode == "code" or not self.ctx.caps.graphics:
            return self.code(block, width)
        job = self.ctx.diagram(block.text, engine)
        lines = []
        if job.path:
            try:
                lines = self.picture(
                    job.path,
                    width,
                    block.lang,
                    screen_fraction=1.0,
                    small=0,
                    scale=1.3 if engine == "math" else 1,
                    buttons=self.diagram_buttons(block, engine),
                )
            except (PagerError, OSError) as err:
                job.error = str(err)
        if lines:
            if block.caption:
                lines += self.wrap([Span(clean(block.caption), self.style("caption"))], width)
            return lines + ([blank(), *self.code(block, width)] if mode == "both" else [])
        lines = self.code(block, width, note="" if job.error else "rendering…")
        if job.error:
            lines += self.wrap([Span(clean(f"⚠ {job.error}"), self.style("error"))], width)
        return lines

    def diagram_buttons(self, block, engine):
        """Buttons for the source of a diagram and for the drawing."""
        from .diagrams import export
        from .parse.org import source_block

        if not self.ctx.mouse:
            return {}
        ctx, text = self.ctx, block.text
        buttons = {"latex" if engine == "math" else engine: Button(clean(text), None)}
        if engine != "math":
            buttons["org"] = Button(clean(block.source or source_block(text, engine)), None)
        if ctx.caps.clipboard:
            for fmt in ("png", "svg"):
                load = partial(lambda fmt: read_image(export(ctx, text, engine, fmt), fmt), fmt)
                buttons[fmt] = Button(skip=None, load=load)
        return buttons

    def image_buttons(self, path):
        """A button for the data of an image file."""
        if not self.ctx.mouse or not self.ctx.caps.clipboard:
            return {}
        name = name_of(probe(path)[2])
        return {name: Button(skip=None, load=partial(read_image, path, name))} if name else {}

    def code(self, block, width, note=""):
        from .ansi import parse_line
        from .detect import language
        from .highlight import tokens
        from .lines import expand_tabs, split_rows

        ground = self.style("codeblock")
        color = self.ctx.theme.color
        lang = "tex" if block.lang == "math" else language(block.lang)
        inner = max(4, width - 2)
        out = []
        label = " ".join(x for x in (block.lang, note) if x)
        head = clean(block.caption or "")
        source = []  # the rows of code before tabs are expanded
        if label or head or self.ctx.mouse:
            tag = self.style("codeblock.label")
            line = Line(fill=ground, width=width)
            tail = f"{label} "
            if self.ctx.mouse:
                line.suffix = [Span(COPY_BUTTON, self.style("codeblock.button")), Span(" ", tag)]
                line.buttons = {COPY_BUTTON: Button()}
                size = spans_width(line.suffix)
                if not label or text_width(tail) + size + 2 > width:  # the button matters more
                    tail = ""
                head = fit(head, width - text_width(tail) - size - 2)
            room = max(1, width - 1 - text_width(head) - text_width(tail) - spans_width(line.suffix))
            line.prefix = [Span(f" {head}" + " " * room + tail, tag)]
            out.append(line)
        elif color:
            out.append(Line([], fill=ground, width=width))
        base = self.style(block.role) if block.role in ("drawer",) else PLAIN
        for row in tokens(self.ctx, block.text, lang):
            spans = []
            for name, text in row:
                if name == "ansi":
                    spans += parse_line(text)[0]
                else:
                    spans.append(Span(clean(text), base.over(self.ctx.theme.code(lang, name))))
            source.append("".join(s.text for s in spans))
            spans = expand_tabs(spans, self.cfg["tab_width"])
            start = 0
            for n, part in enumerate(split_rows(spans, inner)):
                part = [Span(t, ground.over(s)) for t, s in part]
                cont = None if n == 0 else ""
                line = Line(part, [Span(" ", ground)], cont=cont, fill=ground, width=width)
                line.code = CodePlace(source, len(source) - 1, start)
                start += len(line.text)
                out.append(line)
        if color:
            out.append(Line([], fill=ground, width=width))
        for line in out:
            line.code = line.code or CodePlace(source, None, 0)
        return out

    def _image(self, block, width, depth):
        name = os.path.basename(block.path)
        caption = block.caption
        try:
            if not self.ctx.caps.graphics:
                raise PagerError("terminal has no graphics")
            lines = self.picture(block.path, width, name, page=block.page, size=block.size, role=block.role)
        except (PagerError, OSError) as err:
            why = getattr(err, "strerror", None) or str(err)
            text = block.alt if block.alt and block.alt != name else ""
            note = f"[{name}{': ' + text if text else ''}] ({why})"
            if block.page:
                note = f"[page {block.page}] ({why})"
            lines = self.wrap([Span(clean(note), self.style("image"))], width)
            if block.text:
                body = [Span(clean(x), PLAIN) for x in block.text.rstrip().split("\n")]
                lines += [Line(row) for x in body for row in _rows(x, width)]
        else:
            if block.text:
                lines[0].spans = [Span(clean(block.text), PLAIN)]
        if caption:
            lines += self.wrap(self.spans(caption, self.style("caption")), width)
        return lines

    def picture(
        self,
        path,
        width,
        label,
        page=None,
        size=None,
        role=None,
        screen_fraction=None,
        small=None,
        scale=1,
        buttons=None,
    ):
        ctx, cfg = self.ctx, self.cfg
        if buttons is None:
            buttons = {} if page else self.image_buttons(path)
        w, h = size or probe(path)[:2]
        cell = ctx.cell
        screen = (ctx.cols * cell[0], ctx.rows * cell[1])
        invert = False
        if page:
            # Pages keep a readable width and scroll, instead of fitting the height.
            cols = max(4, min(self.wide, round(min(self.wide, 110) * ctx.zoom)))
            rows = max(1, -(-int(h * cols * cell[0] / w) // cell[1]))
            invert = cfg["typeset.invert"] and ctx.theme.variant == "dark"
            resolution = cfg["typeset.resolution"]
        else:
            room = self.wide if role == "whole" else width
            if role == "whole":
                tall = max(1, ctx.rows - 1)
            else:
                tall = max(2, int(ctx.rows * (screen_fraction or cfg["image.max_height"])))
            if buttons:  # they should be on the screen with the image
                tall = max(2, min(tall, ctx.rows - 2))
            w, h = w * scale * ctx.zoom, h * scale * ctx.zoom
            if ctx.zoom != 1:
                tall = max(tall, int(tall * ctx.zoom))
            cols, rows = smart_size(
                w, h, cell, room, tall, cfg["image.upscale"],
                cfg["image.small"] if small is None else small, screen, cfg["image.dpi_scale"],
            )  # fmt: skip
            resolution = 1.0
        target = cols * cell[0]
        cache = ctx.cache

        def load():
            return to_png(cache, path, target, invert, page, resolution)

        key = (path, _mtime(path), page, target, invert)
        line = Line([], image=ImageRef(key, cols, rows, load, label or ""))
        room = self.wide if role == "whole" else width
        return [self.button_line(cols, room, buttons), line] if buttons else [line]


def _mtime(path):
    return os.stat(path).st_mtime_ns


def _rows(span, width):
    from .lines import split_rows

    return split_rows([span], width)


def _shifted(text, style):
    """Super- or subscript text for terminals without text sizing."""
    table = _SUP if style.shift > 0 else _SUB
    plain_style = style._replace(shift=0)
    if all(c in table for c in text):
        return "".join(table[c] for c in text), plain_style
    mark = "^" if style.shift > 0 else "_"
    return (mark + text if len(text) == 1 else f"{mark}({text})"), plain_style


def _words(spans):
    """Yield words as lists of spans, white space as one span, breaks as None.

    Wide characters are words of their own as their scripts have no spaces.
    """
    word = []
    for text, style in spans:
        for m in _WORDS.finditer(text):
            part = m[0]
            if part[0] in " \t\n":
                if word:
                    yield word
                    word = []
                yield None if part == "\n" else [Span(part, style)]
            elif part.isascii() or all(w < 2 for _, w in clusters(part)):
                word.append(Span(part, style))
            else:
                for cluster, w in clusters(part):
                    if w < 2:
                        word.append(Span(cluster, style))
                        continue
                    if word and text_width(word[-1].text) > 1:
                        yield word
                        word = []
                    word.append(Span(cluster, style))
    if word:
        yield word


def _split_breaks(spans):
    rows = [[]]
    for text, style in spans:
        first, *more = text.split("\n")
        rows[-1].append(Span(first, style))
        for part in more:
            rows.append([Span(part, style)])
    return rows


def _share(natural, smallest, room):
    """Column widths that fit `room`, taking space from the widest columns."""
    room = max(room, len(natural))
    if sum(natural) <= room:
        return natural
    floor = [min(s, 24) for s in smallest]
    if sum(floor) > room:
        floor = [1] * len(natural)
    sizes = list(natural)
    while (excess := sum(sizes) - room) > 0:
        able = [i for i in range(len(sizes)) if sizes[i] > floor[i]]
        top = max(sizes[i] for i in able)
        widest = [i for i in able if sizes[i] == top]
        below = max((sizes[i] for i in able if sizes[i] < top), default=0)
        step = max(1, min(-(-excess // len(widest)), top - max(below, 1)))
        for i in widest:
            cutting = min(step, sizes[i] - floor[i], excess)
            sizes[i] -= cutting
            excess -= cutting
            if excess <= 0:
                break
    return sizes


_TEX = re.compile(r"\\([A-Za-z]+)|\\([,;! ])")


def math_text(text):
    """Readable approximation of short inline TeX."""
    from .parse.org import _ENTITIES

    known = {**_ENTITIES, "cdots": "⋯", "ldots": "…", "propto": "∝", "ll": "≪", "gg": "≫", "mapsto": "↦",
             "dagger": "†", "otimes": "⊗", "oplus": "⊕", "varepsilon": "ε", "varphi": "φ", "quad": " ",
             "left": "", "right": "", "mathrm": "", "mathbf": "", "mathcal": "", "text": "", "vec": "", "hat": ""}  # fmt: skip

    def symbol(m):
        if m[2]:
            return " " if m[2] in " ;" else ""
        return known.get(m[1], m[0])

    text = _TEX.sub(symbol, text)
    text = re.sub(r"\^(\{[^{}]*\}|\w)", lambda m: _script(m[1], _SUP, "^"), text)
    text = re.sub(r"_(\{[^{}]*\}|\w)", lambda m: _script(m[1], _SUB, "_"), text)
    return text


def _script(text, table, mark):
    inner = text.strip("{}")
    if all(c in table for c in inner):
        return "".join(table[c] for c in inner)
    return mark + (inner if len(inner) == 1 else f"({inner})")
