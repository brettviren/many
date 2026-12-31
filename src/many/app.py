"""Connects the command line to sources, pipelines and the viewer."""

import os
import sys

from . import term as T
from .cache import Cache
from .context import Context
from .detect import detect
from .errors import PagerError
from .source import open_source


class Options:
    """What the command line asked for."""

    def __init__(self, **kw):
        self.type = None
        self.pipeline = None
        self.typeset = False
        self.color = None
        self.print = False
        self.width = None
        self.squeeze = False
        self.commands = []
        self.__dict__.update(kw)


class Job:
    """A pipeline that is ready to run on a file."""

    def __init__(self, ctx, state):
        from . import pipeline

        self.ctx, self.state = ctx, state
        kind = state.filetype
        ctx.filetype = kind
        ctx.folder, ctx.base = state.source.folder, state.source.base
        self.name, self.stages = pipeline.choose(ctx, kind.key, state.wanted)
        self.slow = any(s.slow for s in self.stages)

    def run(self):
        from . import pipeline

        self.ctx.filetype = self.state.filetype
        content = pipeline.run(self.ctx, self.state.source, self.stages)
        self.state.pipeline = self.name
        return content


def typeset_name(cfg, kind):
    """The pipeline that --typeset selects for a file type."""
    from .pipeline import missing, pipelines

    found = [(n, s) for n, s in pipelines(cfg, kind).items() if s[-1] == "pdf-pages"]
    preferred = cfg.table("pipelines").get(kind)
    for name, stages in sorted(found, key=lambda f: f[0] != preferred):
        if not missing(cfg, stages):
            return name
    if found:
        raise PagerError(f"typesetting {kind} needs {', '.join(missing(cfg, found[0][1]))}")
    raise PagerError(f"do not know how to typeset {kind}")


def copy_through(sources):
    """Behave as cat when output is not a terminal, like less."""
    out = sys.stdout.buffer
    for source in sources:
        if source.url:
            out.write(source.body)
            continue
        head, fd = source.take_stream() if not source.path else (None, None)
        if source.path:
            with open(source.path, "rb") as fp:
                while chunk := fp.read(1 << 20):
                    out.write(chunk)
            continue
        out.write(head)
        while fd is not None and (chunk := os.read(fd, 1 << 16)):
            out.write(chunk)
            out.flush()
    out.flush()


def probe_file(cache):
    """A file to ask the terminal to read, to learn whether it can."""
    if not cache.enabled or os.environ.get("SSH_CONNECTION"):
        return None
    path = os.path.join(cache.files, "probe.rgb")
    try:
        if not os.path.exists(path):
            with open(path, "wb") as fp:
                fp.write(b"\0\0\0")
        return path
    except OSError:
        return None


def print_lines(ctx, view, mode, write):
    """Write a whole view as terminal output."""
    from .lines import Span, fill_end, spans_width
    from .viewer import Viewer

    clip = Viewer.clip
    place = 0
    sent = {}
    store = getattr(view, "store", None)
    i = 0
    while True:
        while store is not None and store.fd is not None and i >= len(view) - 1:
            store.read()
        if i >= len(view):
            return
        line = view.line(i)
        i += 1
        prefix = T.encode(line.prefix, mode)
        if line.image is not None:
            image = line.image
            place += 1
            try:
                if image.key not in sent:
                    ident = (os.getpid() % 30000) * 1000 + 900 - len(sent)
                    write(T.transmit_image(ident, image.load(), ctx.caps.file_transfer))
                    sent[image.key] = ident
            except (PagerError, OSError) as err:
                write(f"{prefix}[{image.label}] ({err})\n")
                continue
            col = T.cells(line.prefix)
            write("\n" * image.rows + f"\x1b[{image.rows}A\r" + (f"\x1b[{col}C" if col else ""))
            write(T.place_image(sent[image.key], place, image.cols) + f"\r\x1b[{image.rows}B")
            continue
        if line.scale:
            # Make room first, so that the text does not scroll while drawn.
            write("\n" * line.scale.s + f"\x1b[{line.scale.s}A\r")
            write(prefix + T.encode(line.spans, mode, line.scale) + f"\r\x1b[{line.scale.s}B")
            continue
        spans = [*line.prefix, *line.spans]
        if not line.wrap:
            spans = clip(None, spans, ctx.cols)
        text = T.encode(spans, mode)
        if line.fill is not None and line.width and mode != "none":
            pad = min(ctx.cols, fill_end(line)) - spans_width(spans)
            if pad > 0:
                text += T.encode([Span(" " * pad, line.fill)], mode)
        write(text + "\n")


def fits_screen(viewer):
    """Whether the whole view fits with room for a shell prompt."""
    view = viewer.view
    store = getattr(view, "store", None)
    while store is not None and store.fd is not None and len(store.lines) <= viewer.ctx.rows:
        store.read()  # less also waits for a screenful here
    if not view.complete:
        return False
    rows = 0
    for i in range(len(view)):
        rows += viewer.height(i)
        if rows > viewer.ctx.rows - 1:
            return False
    return True


def view_files(cfg, paths, opts):
    """View files, or standard input if there are none.  Returns exit status."""
    status = 0
    sources = []
    for path in paths or (["-"] if not sys.stdin.isatty() else []):
        try:
            sources.append(open_source(path, cfg["url.timeout"]))
        except PagerError as err:
            print(f"many: {err}", file=sys.stderr)
            status = 1
    if not sources:
        if not paths:
            raise PagerError("no file given and standard input is a terminal; see many --help")
        return status

    is_terminal = sys.stdout.isatty()
    if not is_terminal and not opts.print:
        copy_through(sources)
        return status

    cache = Cache(os.path.expanduser(cfg["cache.dir"]) or None, cfg["cache.enabled"], cfg["cache.max_mb"])
    mode = T.color_mode(cfg, opts.color)
    if opts.print and not is_terminal:
        # Rich text for another program, without anything terminal specific.
        if not opts.color and cfg["color"] == "auto" and os.environ.get("CLICOLOR_FORCE", "0") == "0":
            mode = "none"
        return print_only(cfg, cache, sources, opts, mode, T.Caps(), status)

    try:
        tty = os.open("/dev/tty", os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        if opts.print:
            return print_only(cfg, cache, sources, opts, mode, T.Caps(), status)
        copy_through(sources)
        return status
    terminal = T.Terminal(tty, sys.stdout.fileno())
    sys.stdout.flush()
    terminal.raw()
    viewer = None
    try:
        if os.environ.get("TERM") not in ("dumb", "linux", None):
            terminal.ask(probe_file(cache))
        # Work that does not need the answer happens before waiting for it.
        states = []
        from .viewer import FileState, Viewer

        for source in sources:
            states.append(FileState(source, detect(source, opts.type, cfg.table("types"))))
        caps = terminal.answer(cfg)
        ctx = Context(cfg, cache, caps, color=mode != "none")
        ctx.squeeze = opts.squeeze
        ctx.cols, ctx.rows, _ = T.window_size(terminal.fd_out)
        for state in states:
            state.wanted = opts.pipeline or (typeset_name(cfg, state.filetype.key) if opts.typeset else None)
        if opts.print:
            terminal.cooked()
            return print_only(cfg, cache, sources, opts, mode, caps, status, ctx, states)
        viewer = Viewer(terminal, ctx, states, Job, watch=cfg["watch"])
        viewer.mode = mode
        for problem in cfg.problems + viewer.keymap.problems:
            viewer.say(problem, True)
        ctx.mouse = cfg["mouse.enabled"]
        viewer.show(0)
        if (
            cfg["quit_if_one_screen"]
            and len(states) == 1
            and not viewer.watch
            and not states[0].busy
            and fits_screen(viewer)
        ):
            terminal.cooked()
            if ctx.mouse:
                ctx.mouse = False  # what is printed has no use for buttons
                viewer.relayout()
            while viewer.pool and any(j.started and not j.path and not j.error for j in ctx._diagrams.values()):
                import time

                time.sleep(0.01)
            viewer.finish_work()
            print_lines(ctx, viewer.view, mode, terminal.write)
            return status
        viewer.enter()
        viewer.run([("start_command", (c,)) for c in opts.commands])
        cache.maybe_prune()
    finally:
        if viewer:
            viewer.leave()
        terminal.cooked()
    return status


def print_only(cfg, cache, sources, opts, mode, caps, status, ctx=None, states=None):
    """Render to standard output without interaction."""
    from .viewer import FileState

    if ctx is None:
        ctx = Context(cfg, cache, caps, color=mode != "none")
        ctx.squeeze = opts.squeeze
        ctx.cols = int(os.environ.get("COLUMNS") or 80)
        states = [FileState(s, detect(s, opts.type, cfg.table("types"))) for s in sources]
        for state in states:
            state.wanted = opts.pipeline or (typeset_name(cfg, state.filetype.key) if opts.typeset else None)
    if opts.width:
        ctx.cols = opts.width
    from .doc import Document
    from .layout import layout

    def write(text):
        sys.stdout.write(text)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for state in states:
        try:
            content = Job(ctx, state).run()
            view = layout(content, ctx) if isinstance(content, Document) else content
            print_lines(ctx, view, mode, write)
        except PagerError as err:
            print(f"many: {state.source.name}: {err}", file=sys.stderr)
            status = 1
        for text in ctx.take_warnings():
            print(f"many: {text}", file=sys.stderr)
    sys.stdout.flush()
    return status
