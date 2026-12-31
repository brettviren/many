"""Pipelines: named sequences of stages from a source to viewable content.

A stage takes the output of the one before.  The first gets a `Source`.  The
last returns a `Document` or a `TextView`.  Stages between them pass the path
of an intermediate file.  See docs/design.md.
"""

import os

from .errors import PagerError, ToolError
from .tools import have

STAGES = {}


class Stage:
    __slots__ = ("name", "run", "needs", "slow", "doc")

    def __init__(self, name, run, needs=(), slow=False, doc=""):
        self.name = name
        self.run = run
        self.needs = needs  # each a program, or a tuple of alternatives
        self.slow = slow
        self.doc = doc

    def missing(self):
        out = []
        for need in self.needs:
            options = need if isinstance(need, tuple) else (need,)
            if not any(have(p) for p in options):
                out.append(" or ".join(options))
        return out


def stage(name, needs=(), slow=False):
    def register(fn):
        STAGES[name] = Stage(name, fn, needs, slow, (fn.__doc__ or "").strip().split("\n")[0])
        return fn

    return register


# Pipelines for each file type.  The first that is usable is the default.
PIPELINES = {
    "markdown": {
        "native": ["markdown-it"],
        "pandoc": ["pandoc"],
        "pdf": ["pandoc-pdf", "pdf-pages"],
        "source": ["highlight"],
    },
    "org": {
        "native": ["org"],
        "pandoc": ["pandoc"],
        "emacs": ["emacs-html", "pandoc"],
        "pdf": ["pandoc-pdf", "pdf-pages"],
        "emacs-pdf": ["emacs-latex", "latexmk", "pdf-pages"],
        "source": ["highlight"],
    },
    "latex": {
        "source": ["highlight"],
        "pdf": ["latexmk", "pdf-pages"],
        "pandoc": ["pandoc"],
    },
    "typst": {"source": ["highlight"], "pdf": ["typst", "pdf-pages"], "pandoc": ["pandoc"]},
    "html": {"pandoc": ["pandoc"], "source": ["highlight"]},
    "rst": {"pandoc": ["pandoc"], "pdf": ["pandoc-pdf", "pdf-pages"], "source": ["highlight"]},
    "ipynb": {"pandoc": ["pandoc"], "pdf": ["pandoc-pdf", "pdf-pages"], "source": ["highlight"]},
    "docx": {"pandoc": ["pandoc"], "pdf": ["pandoc-pdf", "pdf-pages"]},
    "odt": {"pandoc": ["pandoc"], "pdf": ["pandoc-pdf", "pdf-pages"]},
    "epub": {"pandoc": ["pandoc"], "pdf": ["pandoc-pdf", "pdf-pages"]},
    "man": {"man": ["man"], "source": ["highlight"]},
    "pdf": {"pages": ["pdf-pages"], "text": ["pdf-text"]},
    "postscript": {"pages": ["ps2pdf", "pdf-pages"], "source": ["highlight"]},
    "image": {"image": ["image"]},
    "svg": {"image": ["image"], "source": ["highlight"]},
    "dot": {"diagram": ["diagram"], "source": ["highlight"]},
    "mermaid": {"diagram": ["diagram"], "source": ["highlight"]},
    "plantuml": {"diagram": ["diagram"], "source": ["highlight"]},
    "code": {"source": ["highlight"]},
    "ansi": {"text": ["text"]},
    "text": {"text": ["text"]},
    "binary": {"hex": ["hex"]},
}

# Types whose pages or pictures are pointless without graphics.
_NEED_GRAPHICS = {("pdf", "pages"): "text", ("svg", "image"): "source", ("dot", "diagram"): "source",
                  ("mermaid", "diagram"): "source", ("plantuml", "diagram"): "source",
                  ("postscript", "pages"): "source"}  # fmt: skip


def pipelines(cfg, kind):
    """Pipelines for a file type, including the user's, by name."""
    found = dict(PIPELINES.get(kind, PIPELINES["code"]))
    for name, spec in cfg.table("custom_pipelines").items():
        if not isinstance(spec, dict) or not isinstance(spec.get("stages"), list):
            raise PagerError(f"config: custom_pipelines.{name} needs input and stages")
        if spec.get("input") == kind:
            found[name] = spec["stages"]
    return found


def find_stage(cfg, name):
    spec = cfg.table("stages").get(name)
    if spec is not None:
        return _command_stage(name, spec)
    if name not in STAGES:
        raise PagerError(f"unknown pipeline stage {name!r}")
    return STAGES[name]


def missing(cfg, names):
    return [m for n in names for m in find_stage(cfg, n).missing()]


def choose(ctx, kind, wanted=None):
    """Return ``(name, stages)`` of the pipeline to use for a file type."""
    cfg = ctx.cfg
    found = pipelines(cfg, kind)
    name = wanted or cfg.table("pipelines").get(kind)
    if name:
        if name not in found:
            if wanted:
                raise PagerError(f"no pipeline {name!r} for {kind}; available: {', '.join(found)}")
            ctx.warn(f"config: no pipeline {name!r} for {kind}")
        else:
            lacking = missing(cfg, found[name])
            if not lacking:
                return name, [find_stage(cfg, s) for s in found[name]]
            message = f"pipeline {name} needs {', '.join(lacking)}"
            if wanted:
                raise PagerError(message)
            ctx.warn(message)
    for name, stages in found.items():
        if not ctx.caps.graphics and (kind, name) in _NEED_GRAPHICS and _NEED_GRAPHICS[kind, name] in found:
            continue
        if not missing(cfg, stages):
            return name, [find_stage(cfg, s) for s in stages]
    lacking = [m for s in found.values() for m in missing(cfg, s)]
    raise PagerError(f"viewing {kind} needs {', '.join(dict.fromkeys(lacking))}")


def run(ctx, source, stages):
    """Run stages on a source, returning a `Document` or a `TextView`."""
    ctx.folder, ctx.base = source.folder, source.base
    data = source
    for step in stages:
        data = step.run(ctx, data)
    if isinstance(data, str):
        # A user's pipeline may end with a file of any type we can show.
        from .detect import detect
        from .source import Source

        made = Source(data)
        ctx.filetype = detect(made)
        _, rest = choose(ctx, ctx.filetype.key)
        for step in rest:
            made = step.run(ctx, made)
        data = made
    return data


def _as_text(data):
    if isinstance(data, str):
        from .source import Source

        return Source(data).text()
    return data.text()


def _as_file(ctx, data, suffix=""):
    """Path of a file with the content of `data`."""
    if isinstance(data, str):
        return data
    if data.path and not data.packed:
        return data.path
    from .cache import digest

    content = data.data()

    def make(path):
        with open(path, "wb") as fp:
            fp.write(content)

    return ctx.cache.file(digest("input", content), suffix or ".in", make)


def _resolved(ctx, document):
    """The document with links that also work if it came from the web."""
    from .remote import is_remote, resolve_links

    if is_remote(ctx.base):
        resolve_links(document.blocks, ctx.base)
    return document


def _command_stage(name, spec):
    command = spec.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command):
        raise PagerError(f"config: stages.{name} needs a command list")
    suffix = "." + str(spec.get("output", "out")).lstrip(".")

    def work(ctx, data):
        from .cache import digest
        from .tools import run

        path = _as_file(ctx, data)
        with open(path, "rb") as fp:
            key = digest("stage", name, command, fp.read(), os.urandom(8) if ctx.fresh else "")

        def make(out):
            words = {"{in}": path, "{out}": out, "{folder}": ctx.folder}
            args = command
            for word, value in words.items():
                args = [a.replace(word, value) for a in args]
            text = run(args, timeout=ctx.cfg["typeset.timeout"], cwd=ctx.folder)
            if not any("{out}" in c for c in command):
                with open(out, "wb") as fp:
                    fp.write(text)

        return ctx.cache.file(key, suffix, make)

    return Stage(name, work, (command[0],), bool(spec.get("slow", True)), "Command from the configuration")


# Text


@stage("text")
def _text(ctx, source):
    """Show text and terminal output as it is"""
    from .view import LineStore, TextView

    if isinstance(source, str):
        from .source import Source

        source = Source(source)
    data, fd = source.take_stream()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        data, fd = source.text().encode(), None
    return TextView(LineStore(data, fd, squeeze=getattr(ctx, "squeeze", False)), ctx)


@stage("highlight")
def _highlight(ctx, source):
    """Highlight the syntax of source code"""
    from . import highlight
    from .view import LineStore, TextView

    text = _as_text(source)
    lang = ctx.filetype.lang
    view = TextView(LineStore(text.encode("utf-8", "replace")), ctx, lang)
    if not lang or len(text) > ctx.cfg["highlight.max_bytes"]:
        return view
    lines = view.store.lines
    text = "\n".join(lines)
    ready = highlight.cached(ctx, text, lang)
    if ready is None and ctx.submit and len(text) > 30000:
        # Show the text now and add its highlighting when that is done.
        def work():
            made = highlight.tokens(ctx, text, lang)
            return lambda: view.set_tokens(made)

        ctx.submit(work, "highlight")
    else:
        view.tokens = ready if ready is not None else highlight.tokens(ctx, text, lang)
    return view


@stage("hex")
def _hex(ctx, source):
    """Dump binary data in hexadecimal"""
    from .view import HexStore, TextView

    return TextView(HexStore(source.data()), ctx)


@stage("man", needs=[("man", "groff")])
def _man(ctx, source):
    """Format a man page"""
    from .cache import digest
    from .tools import run
    from .view import LineStore, TextView

    path = _as_file(ctx, source, ".man")
    width = min(ctx.cols, 100)
    with open(path, "rb") as fp:
        key = digest("man", width, fp.read())
    out = ctx.cache.get(key)
    if out is None:
        env = {"MANWIDTH": str(width), "MANPAGER": "cat", "MAN_KEEP_FORMATTING": "1"}
        if have("man"):
            out = run(["man", "-l", path], env=env, cwd=ctx.folder)
        else:
            out = run(["groff", "-Tutf8", "-man", f"-rLL={width}n", path], cwd=ctx.folder)
        ctx.cache.put(key, out)
    return TextView(LineStore(out), ctx)


# Documents


@stage("markdown-it")
def _markdown(ctx, source):
    """Parse markdown in Python"""
    from .parse.markdown import parse

    return _resolved(ctx, parse(_as_text(source), ctx.base))


@stage("org")
def _org(ctx, source):
    """Parse org in Python"""
    from .parse.org import parse

    return parse(_as_text(source), ctx.base, ctx.cfg["document.show_drawers"], ctx.cfg["org.attach_dir"])


_PANDOC_FORMATS = {"markdown": "markdown+lists_without_preceding_blankline+emoji"}


def _pandoc_format(ctx, data):
    if isinstance(data, str):
        kind = os.path.splitext(data)[1].lstrip(".")
        kind = {"md": "markdown", "tex": "latex", "htm": "html"}.get(kind, kind)
    else:
        kind = ctx.filetype.name
    return _PANDOC_FORMATS.get(kind, kind)


@stage("pandoc", needs=["pandoc"])
def _pandoc(ctx, data):
    """Parse any format that pandoc reads"""
    from .cache import digest
    from .parse.pandoc import parse
    from .tools import run

    fmt = _pandoc_format(ctx, data)
    if isinstance(data, str):
        with open(data, "rb") as fp:
            content = fp.read()
    else:
        content = data.data()
    key = digest("pandoc", fmt, content)
    tree = ctx.cache.get_json(key)
    folder = None  # of the images that the document contains
    if fmt in ("docx", "odt", "epub", "ipynb"):
        folder = os.path.join(ctx.cache.files, key + ".media")
    if tree is None or (folder and not os.path.isdir(folder)):
        import json

        args = ["pandoc", "-f", fmt, "-t", "json"]
        if folder:
            os.makedirs(folder, exist_ok=True)
            args.append("--extract-media=.")
            tree = json.loads(run(args, content, timeout=60, cwd=folder))
        else:
            tree = json.loads(run([*args, "--sandbox"], content, timeout=60))
        ctx.cache.put_json(key, tree)
    return _resolved(ctx, parse(tree, folder or ctx.base))


@stage("diagram")
def _diagram(ctx, source):
    """Draw a file holding a single diagram"""
    from .doc import Code, Document

    return Document([Code(_as_text(source).rstrip("\n"), ctx.filetype.lang)])


@stage("image")
def _image(ctx, source):
    """Show an image"""
    from .doc import Document, Image

    path = _as_file(ctx, source)
    name = os.path.basename(path) if isinstance(source, str) else source.title
    return Document([Image(path, alt=name, role="whole")])


# Typesetting


@stage("pandoc-pdf", needs=["pandoc", ("pdflatex", "xelatex", "lualatex")], slow=True)
def _pandoc_pdf(ctx, source):
    """Typeset with pandoc and LaTeX"""
    from .cache import digest
    from .tools import run

    cfg = ctx.cfg
    engine = cfg["typeset.pdf_engine"]
    path = _as_file(ctx, source)
    fmt = _pandoc_format(ctx, source)
    args = ["pandoc", "-f", fmt, f"--pdf-engine={engine}", "--pdf-engine-opt=-no-shell-escape"]
    args += [f"--resource-path={ctx.folder}", *cfg["typeset.pandoc_args"]]
    with open(path, "rb") as fp:
        key = digest("pandoc-pdf", args, fp.read(), os.urandom(8) if ctx.fresh else "")

    def make(out):
        try:
            run([*args, "-o", out, path], timeout=cfg["typeset.timeout"], cwd=ctx.folder)
        except ToolError as err:
            error = next((x[2:] for x in err.log.split("\n") if x.startswith("! ")), None)
            raise ToolError(f"{engine}: {error}" if error else str(err), err.log) from None

    return ctx.cache.file(key, ".pdf", make)


@stage("latexmk", needs=["latexmk"], slow=True)
def _latexmk(ctx, data):
    """Typeset LaTeX with latexmk"""
    import shutil

    from .cache import digest
    from .diagrams import tex_error
    from .tools import run

    cfg = ctx.cfg
    path = _as_file(ctx, data, ".tex")
    engine = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}[cfg["typeset.pdf_engine"]]
    # A lasting build folder lets latexmk skip work that is up to date.
    folder = os.path.join(ctx.cache.files, "..", "build") if ctx.cache.enabled else ctx.cache.files
    build = os.path.abspath(os.path.join(folder, digest("latexmk", engine, path)))
    os.makedirs(build, mode=0o700, exist_ok=True)
    args = ["latexmk", engine, "-interaction=nonstopmode", "-halt-on-error", "-latexoption=-no-shell-escape"]
    args += [*cfg["typeset.latexmk_args"], f"-outdir={build}", path]
    stem = os.path.join(build, os.path.splitext(os.path.basename(path))[0])
    try:
        run(args, timeout=cfg["typeset.timeout"], cwd=ctx.folder)
    except ToolError as err:
        raise ToolError(f"latexmk: {tex_error(stem + '.log') or err}", err.log) from None
    with open(stem + ".pdf", "rb") as fp:
        key = digest("latexmk", fp.read())
    return ctx.cache.file(key, ".pdf", lambda out: shutil.copyfile(stem + ".pdf", out))


@stage("typst", needs=["typst"], slow=True)
def _typst(ctx, source):
    """Typeset with typst"""
    from .cache import digest
    from .tools import run

    path = _as_file(ctx, source, ".typ")
    with open(path, "rb") as fp:
        key = digest("typst", fp.read(), os.urandom(8) if ctx.fresh else "")
    command = ["typst", "compile", "--root", ctx.folder, path]
    return ctx.cache.file(key, ".pdf", lambda out: run([*command, out], timeout=ctx.cfg["typeset.timeout"]))


@stage("ps2pdf", needs=["ps2pdf"], slow=True)
def _ps2pdf(ctx, source):
    """Convert PostScript to PDF"""
    from .cache import digest
    from .tools import run

    path = _as_file(ctx, source, ".ps")
    with open(path, "rb") as fp:
        key = digest("ps2pdf", fp.read())
    return ctx.cache.file(key, ".pdf", lambda out: run(["ps2pdf", "-dSAFER", path, out]))


@stage("pdf-pages", needs=["pdfinfo", ("pdftoppm", "mutool")])
def _pdf_pages(ctx, data):
    """Show the pages of a PDF"""
    from .doc import Document, Image
    from .images import pdf_sizes, pdf_text

    path = _as_file(ctx, data, ".pdf")
    sizes = pdf_sizes(path)
    texts = pdf_text(path) if have("pdftotext") else []
    pages = []
    for n, size in enumerate(sizes, 1):
        text = texts[n - 1] if n <= len(texts) else ""
        pages.append(Image(path, alt=f"page {n}", page=n, size=size, text=text, role="page"))
    return Document(pages)


@stage("pdf-text", needs=["pdftotext"])
def _pdf_text(ctx, data):
    """Show the text of a PDF"""
    from .tools import run
    from .view import LineStore, TextView

    out = run(["pdftotext", "-layout", _as_file(ctx, data, ".pdf"), "-"])
    return TextView(LineStore(out.replace(b"\f", b"\n")), ctx)


# Emacs


def _emacs_export(ctx, source, backend, suffix):
    from . import emacs
    from .cache import digest

    text = _as_text(source)
    key = digest("emacs", backend, emacs.version_key(), ctx.folder, text)
    client = emacs.Client(ctx.cfg)
    return ctx.cache.file(key, suffix, lambda out: client.export(text, backend, out, ctx.folder))


@stage("emacs-html", needs=["emacs"])
def _emacs_html(ctx, source):
    """Export org to HTML with Emacs"""
    return _emacs_export(ctx, source, "html", ".html")


@stage("emacs-latex", needs=["emacs"], slow=True)
def _emacs_latex(ctx, source):
    """Export org to LaTeX with Emacs"""
    return _emacs_export(ctx, source, "latex", ".tex")
