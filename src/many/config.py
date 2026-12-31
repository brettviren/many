"""Configuration: built-in defaults, TOML files and command line overrides."""

import os

from . import paths
from .errors import PagerError


class Opt:
    __slots__ = ("default", "doc", "choices", "kind")

    def __init__(self, default, doc, choices=None, kind=None):
        self.default = default
        self.doc = doc
        self.choices = choices
        self.kind = kind or type(default)


# The single definition of every fixed option.
OPTIONS = {
    "color": Opt("auto", "When to use color. NO_COLOR and TERM=dumb also turn it off.", ("auto", "always", "never")),
    "status": Opt("full", "Content of the status line.", ("full", "minimal")),
    "tab_width": Opt(8, "Columns between tab stops."),
    "wrap": Opt(True, "Wrap long lines of text and code files. False chops them (less -S)."),
    "line_numbers": Opt(False, "Number the lines of text and code files (less -N)."),
    "alternate_screen": Opt(True, "Use the alternate screen, restoring the terminal on exit. False is less -X."),
    "quit_if_one_screen": Opt(False, "Print and exit when content fits the screen (less -F)."),
    "watch": Opt(False, "Refresh the view when the file changes."),
    "watch_interval": Opt(0.3, "Seconds between checks for file changes in watch mode."),
    "theme.name": Opt("default", "Color theme. See `many config themes`."),
    "theme.variant": Opt(
        "auto", "Theme variant. Auto asks the terminal for its background.", ("auto", "dark", "light")
    ),
    "terminal.graphics": Opt("auto", "Use the kitty graphics protocol.", ("auto", "on", "off")),
    "terminal.text_size": Opt("auto", "Use the kitty text sizing protocol.", ("auto", "on", "off")),
    "terminal.timeout": Opt(0.4, "Seconds to wait for the terminal to describe itself."),
    "document.max_width": Opt(100, "Widest text of rendered documents, in columns. 0 is no limit."),
    "document.margin": Opt(2, "Columns left of rendered documents."),
    "document.center": Opt(False, "Center documents that are narrower than the terminal."),
    "document.heading_scale": Opt(
        [2.0, 1.75, 1.5, 1.25], "Magnification of the title and then of headings by depth. Others are 1."
    ),
    "document.show_metadata": Opt(True, "Show author, date and front matter."),
    "document.show_drawers": Opt(False, "Show org property and other drawers."),
    "mouse.enabled": Opt(
        True, "Select text, copy source blocks and scroll with the mouse. False leaves the mouse to the terminal."
    ),
    "mouse.copy_to": Opt("both", "Where selected text goes.", ("both", "primary", "clipboard")),
    "mouse.wheel_lines": Opt(3, "Lines to scroll for each step of the mouse wheel."),
    "url.timeout": Opt(20.0, "Seconds to wait for the server of a URL given as a file."),
    "image.max_height": Opt(0.8, "Largest image height as a fraction of the screen."),
    "image.upscale": Opt(3.0, "Largest magnification of small images."),
    "image.small": Opt(0.25, "Small images are magnified up to this fraction of the screen."),
    "image.download_timeout": Opt(20.0, "Seconds to wait for a remote image."),
    "image.dpi_scale": Opt(True, "Scale natural image size with the terminal font size."),
    "diagram.show": Opt("image", "Initial view of diagram code blocks.", ("image", "code", "both")),
    "diagram.format": Opt("svg", "Intermediate format of diagrams.", ("svg", "png")),
    "diagram.math": Opt(True, "Render display math blocks with LaTeX."),
    "diagram.dot": Opt(["dot"], "Command for GraphViz."),
    "diagram.mermaid": Opt(["mmdr"], "Command for mermaid: mmdr, or a program with the options of mmdc."),
    "diagram.plantuml": Opt(["plantuml"], "Command for PlantUML."),
    "diagram.timeout": Opt(30.0, "Seconds before giving up on a diagram."),
    "typeset.pdf_engine": Opt(
        "pdflatex", "LaTeX engine used by pandoc and latexmk.", ("pdflatex", "xelatex", "lualatex")
    ),
    "typeset.latexmk_args": Opt(["-norc"], "Extra latexmk arguments. -norc stops project latexmkrc code from running."),
    "typeset.pandoc_args": Opt(
        ["-V", "geometry:margin=2.5cm", "-V", "colorlinks"], "Extra pandoc arguments when making PDF."
    ),
    "typeset.invert": Opt(False, "Invert page colors when the terminal background is dark."),
    "typeset.timeout": Opt(120.0, "Seconds before giving up on typesetting."),
    "typeset.resolution": Opt(2.0, "Page raster resolution relative to its size on screen."),
    "highlight.engine": Opt(
        "pygments", "Syntax highlighter. `pygments`, `emacs` or a name under [highlight.commands]."
    ),
    "highlight.max_bytes": Opt(2_000_000, "Larger files are shown without highlighting."),
    "search.case": Opt("smart", "Case sensitivity of searches.", ("smart", "ignore", "sensitive")),
    "search.fuzzy_gap": Opt(8, "Most characters skipped between two typed characters of a fuzzy search."),
    "org.attach_dir": Opt(
        "data/", "Folder of org attachments, as org-attach-id-dir in Emacs. Relative to the org file unless absolute."
    ),
    "emacs.command": Opt("emacs", "Emacs program for the private daemon."),
    "emacs.idle_timeout": Opt(3600, "Seconds without use after which the Emacs daemon exits. 0 is never."),
    "emacs.timeout": Opt(30.0, "Seconds to wait for one Emacs request."),
    "cache.enabled": Opt(True, "Keep rendered results between runs."),
    "cache.dir": Opt("", "Cache directory. Empty selects the XDG default."),
    "cache.max_mb": Opt(500, "Cache size above which the oldest entries are removed."),
}

# Tables whose keys the user chooses.
TABLES = {
    "keys": 'Key bindings: "KEY" = "command". An empty command removes a binding.',
    "types": 'File types by name pattern: "*.foo" = "python".',
    "pipelines": 'Pipeline per file type: markdown = "pdf".',
    "custom_pipelines": 'Named pipelines: NAME = {input = "TYPE", stages = ["STAGE", ...]}.',
    "stages": 'Command stages: NAME = {input = "KIND", output = "KIND", command = ["prog", "{in}", "{out}"]}.',
    "highlight.languages": 'Highlighter per language: org = "emacs".',
    "highlight.commands": 'External highlighters writing ANSI: bat = ["bat", "--color=always", "-p", "-l{lang}"].',
}

_BUILTIN_TABLES = {
    "highlight.commands": {
        "bat": ["bat", "--color=always", "--style=plain", "--paging=never", "--language={lang}", "-"],
    },
}


def _flatten(data, prefix=""):
    for key, value in data.items():
        name = prefix + key
        if name in OPTIONS:
            yield name, value
        elif name in TABLES:
            if not isinstance(value, dict):
                raise PagerError(f"config: {name} must be a table")
            yield name, value
        elif isinstance(value, dict) and any(k.startswith(name + ".") for k in (*OPTIONS, *TABLES)):
            yield from _flatten(value, name + ".")
        else:
            yield name, value


def check_value(name, value):
    """Return `value` converted for option `name` or raise `PagerError`."""
    opt = OPTIONS.get(name)
    if opt is None:
        raise PagerError(f"config: unknown option {name}")
    kind = opt.kind
    if kind is float and type(value) is int:
        value = float(value)
    if type(value) is not kind:
        raise PagerError(f"config: {name} must be {_KINDS[kind]}, not {value!r}")
    if opt.choices and value not in opt.choices:
        raise PagerError(f"config: {name} must be one of {', '.join(opt.choices)}, not {value!r}")
    if kind is list:
        want = (int, float) if name == "document.heading_scale" else str
        if not all(isinstance(v, want) for v in value) or (want is str and name.startswith("diagram") and not value):
            raise PagerError(f"config: {name} has an item of the wrong type")
    return value


_KINDS = {bool: "true or false", int: "an integer", float: "a number", str: "a string", list: "a list"}


def parse_value(text):
    """Interpret command line text as a TOML value, else as a plain string."""
    import tomllib

    try:
        return tomllib.loads(f"v = {text}")["v"]
    except tomllib.TOMLDecodeError:
        return text


class Config:
    """Merged settings.  Later layers replace options and extend tables."""

    def __init__(self):
        self.values = {}
        self.origins = {}
        self.tables = {k: dict(_BUILTIN_TABLES.get(k, {})) for k in TABLES}
        self.table_origins = {}
        self.files = []
        self.problems = []

    def __getitem__(self, name):
        if name in self.values:
            return self.values[name]
        return OPTIONS[name].default

    def table(self, name):
        return self.tables[name]

    def set(self, name, value, origin="command line"):
        for table in TABLES:
            if name == table and isinstance(value, dict):
                for key, item in value.items():
                    self.set(f"{table}.{key}", item, origin)
                return
            if name.startswith(table + ".") and name not in OPTIONS:
                key = name[len(table) + 1 :].strip('"')
                self.tables[table][key] = value
                self.table_origins[table, key] = origin
                return
        self.values[name] = check_value(name, value)
        self.origins[name] = origin

    def load(self, path):
        import tomllib

        try:
            with open(path, "rb") as fp:
                data = tomllib.load(fp)
        except tomllib.TOMLDecodeError as err:
            raise PagerError(f"{path}: {err}") from None
        except OSError as err:
            raise PagerError(f"{path}: {err.strerror}") from None
        self.files.append(path)
        for name, value in _flatten(data):
            try:
                self.set(name, value, path)
            except PagerError as err:
                # One bad entry must not keep the user from reading a file.
                self.problems.append(f"{path}: {err}")


def main_file():
    """The configuration file that `many config set` changes by default."""
    return os.environ.get("MANY_CONFIG") or os.path.join(paths.config_dir(), "config.toml")


def host_files():
    import socket

    name = socket.gethostname()
    names = dict.fromkeys((name.split(".")[0], name))
    return [os.path.join(paths.config_dir(), n + ".toml") for n in names if n and "/" not in n]


def load(file=None, use_files=True, overrides=()):
    """Build the configuration from files and ``KEY=VALUE`` overrides."""
    cfg = Config()
    if file:
        cfg.load(file)
    elif use_files:
        if os.environ.get("MANY_CONFIG"):
            cfg.load(main_file())
        else:
            for path in (main_file(), *host_files()):
                if os.path.exists(path):
                    cfg.load(path)
    for item in overrides:
        name, eq, text = item.partition("=")
        if not eq:
            raise PagerError(f"expected KEY=VALUE, not {item!r}")
        value = parse_value(text)
        if name in OPTIONS and OPTIONS[name].kind is str and not isinstance(value, str):
            value = text
        cfg.set(name, value)
    return cfg
