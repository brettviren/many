"""Org mode to `Document`, written for speed rather than full coverage."""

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
    link_urls,
    plain,
)
from ..remote import is_remote, resolve

_HEADING = re.compile(r"(\*+) +(.*)$")
_KEYWORD = re.compile(r"\s*#\+(\w+)(?:\[[^\]]*\])?:\s*(.*)$")
_BEGIN = re.compile(r"\s*#\+begin_(\S+)\s*(.*)$", re.I)
_ITEM = re.compile(r"(\s*)([-+]|\d+[.)]|[A-Za-z][.)]|(?<=\s)\*)(?:\s+|$)(?:\[@(\d+)\]\s*)?(?:\[([ xX-])\](?:\s+|$))?")
_DRAWER = re.compile(r"\s*:([\w-]+):\s*$")
_FIXED = re.compile(r"\s*:(?: (.*)|)$")
_PLANNING = re.compile(r"\s*(?:SCHEDULED|DEADLINE|CLOSED): ")
# Keywords that belong to the element below them.
_AFFILIATED = re.compile(
    r"\s*#\+(?:name|caption|attr_\w+|headers?|plot|results?|tblname|label|data|source|srcname|resname|orgtbl)"
    r"(?:\[.*\])?:",
    re.I,
)
_FORMULA = re.compile(r"\s*#\+tblfm:", re.I)
_FOOTNOTE = re.compile(r"\[fn:([\w-]+)\]\s*(.*)$")
_RULE = re.compile(r"\s*-{5,}\s*$")
_LATEX_ENV = re.compile(r"\s*\\begin\{([\w*]+)\}")
_IMAGE = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|bmp|tiff?|pdf)$", re.I)
_LINK_LINE = re.compile(r"\s*\[\[([^\]]+)\](?:\[([^\]]+)\])?\]\s*$")
_ALONE = re.compile(r"\*+ |\s*#\+|\s*\[\[[^\]]+\](?:\[[^\]]+\])?\]\s*$")  # what may follow an image at once
_PROPERTY = re.compile(r"\s*:([\w-]+):\s+(.*?)\s*$")

_MARKUP = {"*": "bold", "/": "italic", "_": "underline", "+": "strike", "=": "code", "~": "code"}
_INLINE = re.compile(
    r"\[\[(?P<link>(?:[^\]\\]|\\.)+)\](?:\[(?P<desc>.+?)\])?\]"
    r"|<(?P<angle>https?://[^>\s]+)>"
    r"|\[fn:(?P<fn>[\w-]*)(?::(?P<fndef>[^\]]*))?\]"
    r"|(?P<time>[<\[]\d{4}-\d\d-\d\d[^>\]\n]*[>\]](?:--?[<\[]\d{4}-\d\d-\d\d[^>\]\n]*[>\]])?)"
    r"|(?P<cookie>\[\d*(?:/\d*|%)\])"
    r"|\\\((?P<paren>.+?)\\\)|\\\[(?P<brack>.+?)\\\]|\$\$(?P<dollars>[^$]+)\$\$"
    r"|(?<![\w$])\$(?P<dollar>[^\s$](?:[^$\n]*?[^\s$.,])?)\$(?![\w$])"
    r"|\bsrc_(?P<srclang>\w+)(?:\[[^\]]*\])?\{(?P<src>[^}]*)\}"
    r"|(?:(?<=[\s\-('\"{])|(?<![\s\S]))(?P<mark>[*/_+=~])(?P<body>\S|\S(?:.|\n)*?\S)(?P=mark)(?=[\s\-.,;:!?'\")}\[\\]|$)"
    r"|(?<=\S)(?P<shift>[\^_])\{(?P<braced>[^{}]*)\}"
    r"|(?<=\w)\^(?P<sup>[+-]?\w+)"
    r"|\\(?P<entity>[A-Za-z]+)(?:\{\}|(?![A-Za-z]))"
    r"|(?P<br>\\\\\s*(?:\n|$))"
)
_ENTITIES = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "to": "→", "rightarrow": "→", "leftarrow": "←", "gets": "←",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "uparrow": "↑", "downarrow": "↓", "times": "×", "pm": "±",
    "cdot": "⋅", "deg": "°", "infty": "∞", "infin": "∞", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "approx": "≈", "sim": "∼", "equiv": "≡", "sum": "∑", "prod": "∏", "int": "∫",
    "partial": "∂", "nabla": "∇", "in": "∈", "forall": "∀", "exists": "∃", "dots": "…", "hellip": "…",
    "ndash": "–", "mdash": "—", "nbsp": "\u00a0", "copy": "©", "reg": "®", "trade": "™", "euro": "€",
    "amp": "&", "lt": "<", "gt": ">", "slash": "/", "ast": "*", "under": "_", "vert": "|", "vbar": "|",
    "sect": "§", "para": "¶", "bull": "•", "star": "⋆", "check": "✓", "checkmark": "✓", "ell": "ℓ",
    "hbar": "ℏ", "sqrt": "√", "langle": "⟨", "rangle": "⟩", "larr": "←", "rarr": "→", "S": "§",
    "LaTeX": "LaTeX", "TeX": "TeX",
}  # fmt: skip
_HIDDEN_WORDS = {"noindent", "newpage", "clearpage", "pagebreak", "hfill", "vfill", "tableofcontents"}


def parse(text, folder=".", drawers=False, attach_dir="data/"):
    return _Reader(text, folder, drawers, attach_dir).read()


def source_block(text, lang):
    """An org source block, with commas before lines that org would misread."""
    text = re.sub(r"(?m)^(\s*)(,*(?:\*|#\+))", r"\1,\2", text)
    return f"#+begin_src {lang}\n{text}\n#+end_src"


class _Reader:
    def __init__(self, text, folder, drawers, attach_dir):
        self.lines = text.split("\n")
        self.folder = folder
        self.drawers = drawers
        self.todo = {"TODO", "NEXT", "WAITING", "HOLD", "STARTED", "INPROGRESS"}
        self.done = {"DONE", "CANCELLED", "CANCELED"}
        self.meta = {}
        self.footnotes = 0
        self.attach_dirs = list(dict.fromkeys((attach_dir, "data/")))  # org looks in both too
        self.entries = []  # (level, attachment folders) of the current heading and those above it

    def read(self):
        self.settings()
        self.enter(0, 0)
        body = self.blocks(0, len(self.lines))
        head = []
        title = " ".join(self.meta.get("title", ()))
        if title:
            head.append(Heading(0, self.inline(title), src=0))
        if "subtitle" in self.meta:
            head.append(Para(self.inline(" ".join(self.meta["subtitle"])), "subtitle", src=0))
        info = [" ".join(self.meta[k]) for k in ("author", "email", "date") if k in self.meta]
        if any(info):
            head.append(Para(self.inline(" · ".join(i for i in info if i)), "meta", src=0))
        if not title:
            first = next((b for b in body if isinstance(b, Heading)), None)
            title = plain(first.runs) if first else None
        return Document(head + body, title)

    def settings(self):
        for line in self.lines:
            if "#+" not in line:
                continue
            m = _KEYWORD.match(line)
            if not m:
                continue
            key, value = m[1].lower(), m[2].strip()
            if key in ("title", "subtitle", "author", "email", "date"):
                self.meta.setdefault(key, []).append(value)
            elif key in ("todo", "seq_todo", "typ_todo"):
                active, bar, done = value.partition("|")
                active = [re.sub(r"\(.*?\)$", "", w) for w in active.split()]
                done = [re.sub(r"\(.*?\)$", "", w) for w in done.split()]
                if not bar and active:
                    done = [active.pop()]
                self.todo.update(active)
                self.done.update(done)

    # Blocks

    def blocks(self, at, end, base=0):
        """Parse lines ``at`` to ``end``.  `base` is the indentation to ignore."""
        out, para, para_at, begin = [], [], at, at
        attrs = {}
        lines = self.lines

        def flush():
            nonlocal para
            if para:
                out.append(Para(self.inline("\n".join(p.strip() for p in para)), src=para_at))
                para = []

        def add(block, src):
            block.src = src
            if attrs.get("caption") and hasattr(block, "caption"):
                caption = attrs["caption"]
                block.caption = caption if isinstance(block, Code) else self.inline(caption)
            attrs.clear()
            out.append(block)

        while at < end:
            line = lines[at]
            bare = line.lstrip()
            first = bare[:1]
            if not first:
                flush()
                attrs.clear()
                at += 1
                continue
            if first == "*" and line[0] == "*" and (m := _HEADING.match(line)):
                flush()
                attrs.clear()
                self.enter(len(m[1]), at + 1)
                heading = self.heading(m)
                heading.src = at
                out.append(heading)
                at += 1
                if at < end and _PLANNING.match(lines[at]):
                    out.append(Para(self.planning(lines[at].strip()), "meta", src=at))
                    at += 1
                continue
            if first == "#":
                if m := _BEGIN.match(line):
                    flush()
                    stop = self.find_end(at, end, m[1])
                    if stop is not None:
                        block = self.special(m[1].lower(), m[2].strip(), at + 1, stop, attrs)
                        if block is not None:
                            if m[1].lower() == "src":
                                block.source = self.source(begin, at, stop + 1)
                            add(block, at)
                        at = stop + 1
                        continue
                elif m := _KEYWORD.match(line):
                    flush()
                    key = m[1].lower()
                    if key == "caption":
                        attrs["caption"] = m[2]
                    elif key == "name":
                        attrs.setdefault("name", m[2])
                    at += 1
                    continue
                elif bare in ("#",) or bare.startswith("# ") or bare.startswith("#+"):
                    flush()
                    at += 1
                    continue
            elif first == ":":
                if m := _DRAWER.match(line):
                    stop = next((i for i in range(at + 1, end) if lines[i].strip().lower() == ":end:"), None)
                    if stop is not None:
                        flush()
                        if self.drawers:
                            body = [x.strip() for x in lines[at + 1 : stop]]
                            add(Code("\n".join(body), None, m[1], "drawer"), at)
                        at = stop + 1
                        continue
                if _FIXED.match(line):
                    flush()
                    start = at
                    while at < end and (m := _FIXED.match(lines[at])):
                        at += 1
                    body = [_FIXED.match(x)[1] or "" for x in lines[start:at]]
                    add(Code("\n".join(body), None, role="output"), start)
                    continue
            elif first == "|":
                flush()
                start = at
                while at < end and lines[at].lstrip().startswith("|"):
                    at += 1
                table = self.table(lines[start:at])
                if table:
                    last = at
                    while last < end and _FORMULA.match(lines[last]):
                        last += 1
                    table.source = self.source(begin, start, last)
                    add(table, start)
                continue
            elif first == "-" and _RULE.match(line):
                flush()
                add(Rule(), at)
                at += 1
                continue
            elif first == "[" and (m := _FOOTNOTE.match(line)):
                flush()
                stop = at + 1
                while stop < end and lines[stop].strip() and not _FOOTNOTE.match(lines[stop]) and lines[stop][0] != "*":
                    stop += 1
                text = "\n".join([m[2], *(x.strip() for x in lines[at + 1 : stop])])
                add(List([Item([Para(self.inline(text))], term=[Run(f"[{m[1]}]", ("footnote",))])], tight=True), at)
                at = stop
                continue
            elif first == "\\" and (m := _LATEX_ENV.match(line)):
                tail = "\\end{%s}" % m[1]
                stop = next((i for i in range(at, end) if tail in lines[i]), None)
                if stop is not None:
                    flush()
                    add(Code("\n".join(lines[at : stop + 1]), "math"), at)
                    at = stop + 1
                    continue
            elif first in "\\$" and bare.startswith(("\\[", "$$")) and not para:
                close = "\\]" if first == "\\" else "$$"
                stop = next((i for i in range(at, end) if close in lines[i][(3 if i == at else 0) :]), None)
                if stop is not None and lines[stop].rstrip().endswith(close):
                    body = "\n".join(lines[at : stop + 1]).strip()[2:-2].strip("\n")
                    add(Code(body, "math"), at)
                    at = stop + 1
                    continue
            if _ITEM.match(line) and (line[0].isspace() or first != "*"):
                flush()
                block, stop = self.list(at, end)
                add(block, at)
                at = stop
                continue
            if m := _LINK_LINE.match(line):
                path = self.local_image(m[1], m[2])
                alone = not para and (
                    at + 1 >= end or not lines[at + 1].strip() or attrs or _ALONE.match(lines[at + 1])
                )
                if path and alone:
                    add(Image(path, alt=os.path.basename(path)), at)
                    at += 1
                    continue
            if not para:
                para_at = at
            para.append(line)
            at += 1
        flush()
        return out

    def find_end(self, at, end, name):
        want = f"#+end_{name}".lower()
        for i in range(at + 1, end):
            if self.lines[i].strip().lower() == want:
                return i
        return None

    def raw(self, at, end):
        """Literal text of a block without common indentation or comma escapes."""
        import textwrap

        text = textwrap.dedent("\n".join(self.lines[at:end]).expandtabs())
        return re.sub(r"^(\s*),(\*|#\+|,)", r"\1\2", text, flags=re.M)

    def special(self, kind, args, at, end, attrs):
        if kind == "src":
            words = args.split()
            lang = words[0] if words and words[0][0] not in ":-" else None
            return Code(self.raw(at, end), lang, attrs.get("name"))
        if kind in ("example", "export"):
            lang = args.split()[0] if args and kind == "export" else None
            return Code(self.raw(at, end), lang)
        if kind == "comment":
            return None
        if kind == "verse":
            return Lines(self.inline(self.raw(at, end), breaks=True), "quote")
        body = self.blocks(at, end)
        if kind == "quote":
            return Quote(body, "quote")
        if kind == "center":
            return Quote(body, "plain")
        admonition = ADMONITIONS.get(kind)
        if admonition:
            return Quote(body, admonition, args or kind.capitalize())
        return Quote(body, "quote", kind.replace("_", " ").capitalize())

    def heading(self, m):
        level, text = len(m[1]), m[2]
        runs, extra = [], []
        word, _, rest = text.partition(" ")
        if word in self.todo or word in self.done:
            runs += [Run(word, ("todo" if word in self.todo else "done",)), Run(" ")]
            text = rest.lstrip()
        if p := re.match(r"\[#(\w+)\]\s*", text):
            runs += [Run(f"[{p[1]}]", ("priority",)), Run(" ")]
            text = text[p.end() :]
        if t := re.search(r"\s+:([\w@#%:]+):\s*$", text):
            extra = [Run(" ".join(t[1].split(":")), ("tag",))]
            text = text[: t.start()]
        return Heading(level, runs + self.inline(text), extra)

    def planning(self, text):
        out = []
        for part in re.split(r"((?:SCHEDULED|DEADLINE|CLOSED):)", text):
            if part.endswith(":"):
                out.append(Run(part.rstrip(":").capitalize(), ("bold",)))
            elif part:
                out += self.inline(" " + part.strip() + "  ")
        return out

    def source(self, begin, start, stop):
        """The lines of an element, with the keywords above that belong to it."""
        import textwrap

        while start > begin and _AFFILIATED.match(self.lines[start - 1]):
            start -= 1
        return textwrap.dedent("\n".join(self.lines[start:stop]))

    def table(self, lines):
        rows, head, aligns = [], [], []
        for line in lines:
            line = line.strip()
            if re.match(r"\|-[-+|: ]*$", line):
                if rows and not head:
                    head, rows = rows, []
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if any(cells) and all(re.fullmatch(r"<[lcr]?\d*>|", c) for c in cells):
                names = {"l": "left", "c": "center", "r": "right"}
                aligns = [names.get(c[1:2]) for c in cells]
                continue
            rows.append(cells)
        if not rows:
            head, rows = [], head
        if not rows:
            return None
        if not aligns:
            columns = max(len(r) for r in rows)
            for col in range(columns):
                values = [r[col] for r in rows if col < len(r) and r[col]]
                numeric = sum(bool(re.fullmatch(r"[<>]?[-+]?[\d.,]+(?:e[-+]?\d+)?%?", v)) for v in values)
                aligns.append("right" if values and numeric * 2 > len(values) else None)
        return Table([[self.inline(c) for c in r] for r in head], [[self.inline(c) for c in r] for r in rows], aligns)

    def list(self, at, end):
        """Parse the list starting at a line, returning it and the line after."""
        lines = self.lines
        first = _ITEM.match(lines[at])
        indent = len(first[1].expandtabs())
        ordered = first[2][0].isalnum()
        items, tight = [], True
        start = int(first[3] or 1) if ordered else None
        while at < end:
            m = _ITEM.match(lines[at])
            if not m or len(m[1].expandtabs()) != indent or (not indent and m[2] == "*"):
                break
            stop, blanks, inside = at + 1, 0, None
            while stop < end:
                line = lines[stop]
                if inside:
                    if line.strip().lower() == inside:
                        inside = None
                elif not line.strip():
                    blanks += 1
                    if blanks == 2:
                        break
                    stop += 1
                    continue
                elif len(line.expandtabs()) - len(line.expandtabs().lstrip()) <= indent:
                    break
                elif b := _BEGIN.match(line):
                    inside = f"#+end_{b[1]}".lower()
                blanks = 0
                stop += 1
            last = stop
            while last > at + 1 and not lines[last - 1].strip():
                last -= 1
            check = {" ": "todo", "x": "done", "X": "done", "-": "partial"}.get(m[4])
            text, term = lines[at][m.end() :], None
            if not ordered and (d := re.match(r"(.*?)\s+::(?:\s+|$)", text)):
                term, text = self.inline(d[1]), text[d.end() :]
            # Let the block parser see the rest of the first line in place.
            saved, lines[at] = lines[at], " " * (indent + 2) + text
            body = self.blocks(at, last)
            lines[at] = saved
            items.append(Item(body, check, term, src=at))
            follows = stop < end and (n := _ITEM.match(lines[stop])) and len(n[1].expandtabs()) == indent
            if follows and last != stop:
                tight = False
            if blanks == 2:
                at = stop + 1
                break
            at = stop
        return List(items, start, tight), at

    # Inline text

    def enter(self, level, at):
        """Note the attachment folders of an entry whose first line is `at`."""
        while self.entries and self.entries[-1][0] >= level:
            self.entries.pop()
        lines = self.lines
        if level and at < len(lines) and _PLANNING.match(lines[at]):
            at += 1
        while not level and at < len(lines) and (not lines[at].strip() or lines[at].startswith("#")):
            at += 1  # the properties of the whole file may follow comments
        found = {}
        if at < len(lines) and lines[at].strip().upper() == ":PROPERTIES:":
            for line in lines[at + 1 :]:
                m = _PROPERTY.match(line)
                if not m:
                    break
                found[m[1].upper()] = m[2]
        folders = [found[k] for k in ("DIR", "ATTACH_DIR") if k in found]
        if ident := found.get("ID"):
            parts = [f"{ident[:n]}/{ident[n:]}" for n in (2, 6) if len(ident) > n] + [f"__/{ident[0]}/{ident}"]
            folders += [os.path.join(base, part) for base in self.attach_dirs for part in parts]
        self.entries.append((level, folders))

    def locate(self, *parts):
        """Path of a file named by the document, or its URL if the document has one."""
        if is_remote(self.folder):
            return resolve(self.folder, "/".join(p.rstrip("/") for p in parts))
        return os.path.normpath(os.path.join(self.folder, *map(os.path.expanduser, parts)))

    def attachment(self, name):
        """Path of an attachment of the current entry or one that holds it."""
        paths = [self.locate(folder, name) for _, folders in reversed(self.entries) for folder in folders]
        # If there is no such file then the view tells so.
        return next((p for p in paths if os.path.exists(p)), paths[0] if paths else None)

    def local_image(self, target, description=None):
        """Path of the image that a link shows, or None if it is just a link."""
        if target.startswith("attachment:"):
            name = target.removeprefix("attachment:")
            # Org describes attachments by their names, which says nothing new.
            shown = _IMAGE.search(name) and description in (None, name)
            return self.attachment(name) if shown else None
        if description:
            return None
        target = target.removeprefix("file:")
        if re.match(r"[a-zA-Z][\w+.-]*:", target) or not _IMAGE.search(target):
            return None
        return self.locate(target)

    def inline(self, text, roles=(), breaks=False):
        out, pos = [], 0

        def flat(part):
            return part if breaks else part.replace("\n", " ")

        for m in _INLINE.finditer(text):
            made = self.fragment(m, roles)
            if made is None:
                continue
            if m.start() > pos:
                out += link_urls(flat(text[pos : m.start()]), roles)
            out += made
            pos = m.end()
        if pos < len(text):
            out += link_urls(flat(text[pos:]), roles)
        return out

    def fragment(self, m, roles):
        kind = m.lastgroup
        if m["link"]:
            target = m["link"].replace("\\", "")
            path = self.local_image(target, m["desc"])
            if is_remote(self.folder) and re.match(r"file:(?!/)|\.{0,2}/", target):
                target = resolve(self.folder, target.removeprefix("file:"))
            if path:
                return [Run(os.path.basename(path), (*roles, "image"), target, path)]
            text = m["desc"] or re.sub(r"^(?:file|id):", "", target)
            return [r._replace(href=target) for r in self.inline(text, (*roles, "link"))]
        if m["angle"]:
            return [Run(m["angle"], (*roles, "link"), m["angle"])]
        if m["fn"] is not None:
            label = m["fn"]
            if not label:
                self.footnotes += 1
                label = str(self.footnotes)
            out = [Run(f"[{label}]", (*roles, "footnote"), "" if m["fndef"] else None)]
            if m["fndef"]:
                out += [Run(" (", roles), *self.inline(m["fndef"], roles), Run(")", roles)]
            return out
        if m["time"]:
            return [Run(m["time"], (*roles, "timestamp"))]
        if m["cookie"]:
            return [Run(m["cookie"], (*roles, "tag"))]
        for name in ("paren", "brack", "dollars", "dollar"):
            if m[name]:
                return [Run(m[name].strip().replace("\n", " "), (*roles, "math"))]
        if m["srclang"]:
            return [Run(m["src"], (*roles, "code"))]
        if m["mark"]:
            role = _MARKUP[m["mark"]]
            if role == "code":
                return [Run(m["body"].replace("\n", " "), (*roles, "code"))]
            return self.inline(m["body"], (*roles, role))
        if m["shift"]:
            return self.inline(m["braced"], (*roles, "sup" if m["shift"] == "^" else "sub"))
        if m["sup"]:
            return [Run(m["sup"], (*roles, "sup"))]
        if kind == "entity":
            name = m["entity"]
            if name in _HIDDEN_WORDS:
                return []
            return [Run(_ENTITIES[name], roles)] if name in _ENTITIES else None
        if kind == "br":
            return [Run("\n", roles)]
        return None
