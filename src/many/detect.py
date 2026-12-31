"""Decide the type of content from its name and its first bytes."""

import os
import re
from collections import namedtuple
from fnmatch import fnmatch


# name: the type that selects a pipeline.  lang: language for highlighting.
# why: explanation shown by `many info`.
class FileType(namedtuple("FileType", "name lang why", defaults=(None, ""))):
    __slots__ = ()

    @property
    def key(self):
        """What pipelines are chosen by: the type, or the language of code."""
        return self.lang if self.name == "code" else self.name


# Types with their own rendering, and the language of their source text.
RICH = {
    "markdown": "markdown",
    "org": "org",
    "latex": "tex",
    "typst": "typst",
    "html": "html",
    "rst": "rst",
    "ipynb": "json",
    "docx": None,
    "odt": None,
    "epub": None,
    "man": "groff",
    "pdf": None,
    "postscript": "postscript",
    "image": None,
    "svg": "xml",
    "dot": "dot",
    "mermaid": "mermaid",
    "plantuml": "plantuml",
    "ansi": None,
    "text": None,
    "binary": None,
}

_SUFFIX = {
    "md": "markdown",
    "markdown": "markdown",
    "mkd": "markdown",
    "mdown": "markdown",
    "qmd": "markdown",
    "org": "org",
    "tex": "latex",
    "ltx": "latex",
    "typ": "typst",
    "html": "html",
    "htm": "html",
    "xhtml": "html",
    "rst": "rst",
    "ipynb": "ipynb",
    "docx": "docx",
    "odt": "odt",
    "epub": "epub",
    "pdf": "pdf",
    "ps": "postscript",
    "eps": "postscript",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "gif": "image",
    "webp": "image",
    "bmp": "image",
    "tif": "image",
    "tiff": "image",
    "ico": "image",
    "ppm": "image",
    "pgm": "image",
    "avif": "image",
    "svg": "svg",
    "dot": "dot",
    "gv": "dot",
    "mmd": "mermaid",
    "mermaid": "mermaid",
    "puml": "plantuml",
    "plantuml": "plantuml",
    "pu": "plantuml",
    "txt": "text",
    "text": "text",
    "log": "text",
    "ans": "ansi",
    "ansi": "ansi",
    # Languages, for speed and where Pygments has no or an ambiguous answer.
    "py": "python",
    "pyi": "python",
    "c": "c",
    "h": "cpp",
    "cpp": "cpp",
    "cc": "cpp",
    "cxx": "cpp",
    "hpp": "cpp",
    "hh": "cpp",
    "hxx": "cpp",
    "ixx": "cpp",
    "js": "javascript",
    "mjs": "javascript",
    "ts": "typescript",
    "tsx": "tsx",
    "rs": "rust",
    "go": "go",
    "java": "java",
    "rb": "ruby",
    "sh": "bash",
    "bash": "bash",
    "zsh": "zsh",
    "fish": "fish",
    "el": "elisp",
    "lisp": "common-lisp",
    "toml": "toml",
    "json": "json",
    "jsonl": "json",
    "yaml": "yaml",
    "yml": "yaml",
    "ini": "ini",
    "cfg": "ini",
    "conf": "ini",
    "xml": "xml",
    "css": "css",
    "sql": "sql",
    "diff": "diff",
    "patch": "diff",
    "cmake": "cmake",
    "lua": "lua",
    "jsonnet": "jsonnet",
    "libsonnet": "jsonnet",
    "nix": "nix",
    "service": "ini",
    "desktop": "ini",
}
_NAMES = {
    "makefile": "make",
    "gnumakefile": "make",
    "dockerfile": "docker",
    "containerfile": "docker",
    "cmakelists.txt": "cmake",
    "wscript": "python",
    "sconstruct": "python",
    "justfile": "make",
    ".bashrc": "bash",
    ".profile": "bash",
    ".gitconfig": "ini",
    ".gitignore": "text",
    "readme": "text",
    "license": "text",
    "copying": "text",
    "uv.lock": "toml",
    "cargo.lock": "toml",
}
_INTERPRETERS = {
    "python": "python",
    "bash": "bash",
    "sh": "bash",
    "dash": "bash",
    "zsh": "zsh",
    "fish": "fish",
    "node": "javascript",
    "perl": "perl",
    "ruby": "ruby",
    "awk": "awk",
    "gawk": "awk",
    "lua": "lua",
    "emacs": "elisp",
    "make": "make",
    "osascript": "applescript",
    "Rscript": "r",
    "tclsh": "tcl",
}
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image"),
    (b"\xff\xd8\xff", "image"),
    (b"GIF8", "image"),
    (b"BM", "image"),
    (b"II*\x00", "image"),
    (b"MM\x00*", "image"),
    (b"\x00\x00\x01\x00", "image"),
    (b"%PDF-", "pdf"),
    (b"%!PS", "postscript"),
)
# Types that servers name, where these say more than the content does.
_MIMES = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/markdown": "markdown",
    "text/x-markdown": "markdown",
    "text/org": "org",
    "text/x-org": "org",
    "text/x-rst": "rst",
    "text/prs.fallenstein.rst": "rst",
    "text/x-tex": "latex",
    "application/x-tex": "latex",
    "application/x-latex": "latex",
    "text/vnd.graphviz": "dot",
    "application/pdf": "pdf",
    "application/postscript": "postscript",
    "application/epub+zip": "epub",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/x-ipynb+json": "ipynb",
    "image/svg+xml": "svg",
}
# Names used in code blocks, mode lines and shells for Pygments' languages.
ALIASES = {
    "emacs-lisp": "elisp", "c++": "cpp", "sh": "bash", "shell": "bash", "shell-script": "bash", "ksh": "bash",
    "console": "console", "jupyter-python": "python", "ipython": "python", "py": "python", "conf": "ini",
    "conf-unix": "ini", "conf-toml": "toml", "js": "javascript", "makefile": "make", "makefile-gmake": "make",
    "graphviz": "dot", "graphviz-dot": "dot", "gv": "dot", "puml": "plantuml", "uml": "plantuml",
    "latex": "tex", "mmd": "mermaid", "md": "markdown", "yml": "yaml", "patch": "diff", "dockerfile": "docker",
    "nxml": "xml", "gfm": "markdown", "rs": "rust", "f90": "fortran", "text": None, "txt": None,
    "plain": None, "plaintext": None, "fundamental": None, "example": None, "none": None, "": None,
}  # fmt: skip


def language(name):
    """Normalize the name of a language, returning None for plain text."""
    name = (name or "").strip().lower()
    return ALIASES.get(name, name)


def _typed(name, why):
    """Build a FileType from a type or language name."""
    if name in RICH:
        return FileType(name, RICH[name], why)
    lang = language(name)
    if lang is None:
        return FileType("text", None, why)
    for rich in ("markdown", "org", "dot", "mermaid", "plantuml"):
        if lang == rich:
            return FileType(rich, RICH[rich], why)
    return FileType("code", lang, why)


def known_types():
    """Names accepted by --type besides Pygments' languages."""
    return sorted({*RICH, *_SUFFIX.values(), *_NAMES.values()})


def by_name(name, patterns=None):
    base = os.path.basename(name)
    for pattern, kind in (patterns or {}).items():
        if fnmatch(base, pattern):
            return _typed(kind, f"name matches {pattern!r} in the configuration")
    low = base.lower()
    if low in _NAMES:
        return _typed(_NAMES[low], f"file name {base}")
    stem, dot, suffix = low.rpartition(".")
    if dot and stem and suffix in _SUFFIX:
        return _typed(_SUFFIX[suffix], f"file name suffix .{suffix}")
    if dot and stem and suffix in "123456789" and suffix:
        return FileType("man?", "groff", f"file name suffix .{suffix}")
    return None


def _zip_type(data):
    if b"word/" in data:
        return "docx"
    if b"application/epub+zip" in data[:200]:
        return "epub"
    if b"application/vnd.oasis.opendocument.text" in data[:200]:
        return "odt"
    return "binary"


def _markdown_score(text):
    """Count kinds of evidence, since one kind alone occurs in other formats."""
    kinds = (
        r"^#{1,6} \S.*\n(?:\s*\n|=)",
        r"^(?:```|~~~)",
        r"\[[^\]\n]+\]\([^)\s]+\)",
        r"(?<!\*)\*\*\w[^*\n]*\*\*(?!\*)",
        r"^\S.*\n(?:={3,}|-{3,})\s*$",
        r"^[-*+] \S",
        r"^\|?[ :]*-{3,}[ :]*\|",
    )
    return sum(1 for k in kinds if re.search(k, text, re.M))


def by_content(data):
    """Type from content alone, or None when it is unremarkable text."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return FileType(kind, RICH[kind], f"signature {magic[:8]!r}")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return FileType("image", None, "WEBP signature")
    if data.startswith(b"PK\x03\x04"):
        kind = _zip_type(data)
        return FileType(kind, None, "zip archive content")
    if data[:4] == b"\x7fELF" or (b"\x00" in data[:8192] and data[:2] not in (b"\xff\xfe", b"\xfe\xff")):
        return FileType("binary", None, "contains NUL bytes")

    text = data.decode("utf-8", "replace")
    from .ansi import looks_ansi

    if looks_ansi(text):
        return FileType("ansi", None, "contains terminal formatting")
    first, _, rest = text.lstrip("\ufeff").partition("\n")
    if first.startswith("#!"):
        words = first[2:].split()
        words = [w for w in words if not w.startswith("-") and "=" not in w]
        if words and os.path.basename(words[0]) == "env":
            words = words[1:]
        if words:
            program = os.path.basename(words[0])
            for name in (program, re.sub(r"[\d.]+$", "", program)):
                if name in _INTERPRETERS:
                    return _typed(_INTERPRETERS[name], f"interpreter {program}")
        if "uv run" in first:
            return _typed("python", "interpreter uv")
    second = rest.partition("\n")[0]
    for line in (first, second):
        m = re.search(r"-\*-\s*(?:.*?\bmode:\s*)?([\w+-]+)\s*(?:;.*)?-\*-", line)
        if m:
            return _typed(m[1].lower(), "Emacs mode line")
    lines = text.split("\n")
    for line in (*lines[:5], *(lines[-5:] if len(data) < 65536 else ())):
        m = re.search(r"\b(?:vim?|ex):.*?\b(?:ft|filetype|syntax)=(\w+)", line)
        if m:
            return _typed(m[1].lower(), "vim modeline")
    return _by_text(text)


def _by_text(text):
    start = text.lstrip()[:2000]
    low = start.lower()

    def has(pattern, flags=re.M):
        return re.search(pattern, text, flags)

    if low.startswith("<?xml") or low.startswith("<svg"):
        if re.search(r"<svg[\s>]", low):
            return FileType("svg", "xml", "svg element")
        return _typed("xml", "XML declaration")
    if low.startswith(("<!doctype html", "<html")):
        return _typed("html", "HTML document")
    if re.match(r"(?:diff --git |Index: \S|--- \S.*\n\+\+\+ \S)", start) or (
        has(r"^diff --git ") or has(r"^--- \S.*\n\+\+\+ \S.*\n@@ ")
    ):
        return _typed("diff", "diff header")
    if start.startswith("@startuml"):
        return _typed("plantuml", "@startuml")
    if re.match(r"(?:strict\s+)?(?:di)?graph\s*(?:\"[^\"]*\"|\w*)\s*\{", start):
        return _typed("dot", "graph statement")
    if re.match(r"(?:(?:graph|flowchart)\s+(?:TB|TD|BT|RL|LR)\b|sequenceDiagram|classDiagram|gantt\s)", start):
        return _typed("mermaid", "mermaid keyword")
    if start.startswith("\\documentclass") or has(r"^\\begin\{document\}"):
        return _typed("latex", "LaTeX document")
    if has(r"^\.(?:TH|Dd) .*") and has(r"^\.S[Hh] "):
        return _typed("man", "man page macros")
    if has(r"^#\+(?:title|author|startup|options|begin_\w+)\b", re.M | re.I) or has(r"^\* .*\n(?:.*\n)*?\*\* "):
        return _typed("org", "org keywords or headings")
    if start[:1] in "{[" and _is_json(text):
        return _typed("json", "parses as JSON")
    if re.match(r"\[[\w.\" -]+\]\s*\n", start) and has(r"^[\w.-]+\s*="):
        return _typed("toml" if has(r"^[\w.-]+ = [\"\[{\d]") else "ini", "section header")
    if start.startswith("---\n") and has(r"^[\w-]+:(?: |$)") and _markdown_score(text) < 2:
        return _typed("yaml", "YAML document")
    if _markdown_score(text) >= 3:
        return _typed("markdown", "markdown syntax")
    if has(r"^(?:from [\w.]+ import |import [\w.]+$)") and has(r"^(?:def|class) \w+.*:"):
        return _typed("python", "Python statements")
    if has(r"^#include\s*[<\"]"):
        return _typed("cpp", "#include directive")
    return None


def _is_json(text):
    import json

    try:
        json.loads(text)
        return True
    except ValueError as err:
        # The head of a long document is cut off at its end.
        return len(text) > 60000 and getattr(err, "pos", 0) > len(text) - 5000
    except RecursionError:
        return False


def _by_pygments(name):
    from pygments.lexers import find_lexer_class_for_filename

    cls = find_lexer_class_for_filename(name)
    if cls is None or not cls.aliases or cls.aliases[0] == "text":
        return None
    return _typed(cls.aliases[0], "file name known to Pygments")


def _by_mime(mime):
    """Type of what a server calls by a name that is not vague, or None."""
    kind = _MIMES.get(mime) or ("image" if mime and mime.startswith("image/") else None)
    return _typed(kind, f"Content-Type {mime}") if kind else None


def _language_by_mime(mime):
    from pygments.lexers import get_lexer_for_mimetype
    from pygments.util import ClassNotFound

    try:
        names = get_lexer_for_mimetype(mime).aliases
    except ClassNotFound:
        return None
    return _typed(names[0], f"Content-Type {mime}") if names and names[0] != "text" else None


def detect(source, override=None, patterns=None):
    """Return the `FileType` of a `Source`."""
    if override:
        return _typed(override.lower(), "given by the user")
    head = source.head()
    name = source.display_name
    named = by_name(name, patterns) if name else None
    claimed = _by_mime(source.mimetype)
    # Web pages about a file, or made by a program, can have its name.
    if claimed and claimed.name == "html" and re.search(rb"<(?:!doctype\s+html|html|head|body)[\s>]", head, re.I):
        return claimed
    if claimed and named is None:
        return claimed
    found = None
    if named is None or named.name in ("text", "man?", "image", "pdf") or b"\x00" in head[:1024]:
        found = by_content(head)
    if named is not None and named.name == "man?":
        if re.search(rb"^['.](?:\\\"|TH|Dd|so|SH)", head, re.M):
            return FileType("man", "groff", named.why)
        named = None
    if named is not None and named.name == "text" and found and found.name not in ("ansi", "binary"):
        return named  # an explicit .txt or .log is not guessed at
    if found is not None and not (named and found.name == "binary" and named.lang is None):
        return found
    if named is not None:
        return named
    if source.mimetype:
        found = _language_by_mime(source.mimetype)
        if found:
            return found
    if name:
        found = _by_pygments(name)
        if found:
            return found
    return FileType("text", None, "nothing more specific was recognized")
