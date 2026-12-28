"""Render diagram source code to images with external programs."""

import os
import re

from .errors import ToolError

ENGINES = {"dot": "dot", "mermaid": "mermaid", "plantuml": "plantuml", "math": "math"}


def engine_of(cfg, lang):
    """Name of the engine that draws `lang`, or None if it is not a diagram."""
    from .detect import language

    if lang in ENGINES:
        engine = ENGINES[lang]
    else:
        engine = ENGINES.get(language(lang))
    if engine == "math" and not cfg["diagram.math"]:
        return None
    return engine


def render(ctx, text, engine):
    """Draw a diagram and return the path of an SVG or PNG file."""
    from .cache import digest

    cfg = ctx.cfg
    dark = ctx.theme.variant == "dark"
    ink = ctx.foreground
    fmt = cfg["diagram.format"]
    command = [] if engine == "math" else cfg[f"diagram.{engine}"]
    key = digest("diagram", engine, command, fmt, dark, ink, cfg["typeset.pdf_engine"], text)
    make = globals()["_" + engine]
    suffix = ".svg" if fmt == "svg" or engine == "math" else ".png"
    timeout = cfg["diagram.timeout"]
    return ctx.cache.file(key, suffix, lambda out: make(ctx, text, command, out, suffix[1:], dark, ink, timeout))


def _dot(ctx, text, command, out, fmt, dark, ink, timeout):
    from .tools import run

    # Defaults that colours set in the source override.
    style = ["-Gbgcolor=transparent"]
    style += [f"-{part}{name}={ink}" for part in "GNE" for name in ("color", "fontcolor")]
    style += [f"-{part}fontname=sans-serif" for part in "GNE"]
    run([*command, f"-T{fmt}", *style, "-o", out], text.encode(), timeout, cwd=ctx.folder)


def _mermaid(ctx, text, command, out, fmt, dark, ink, timeout):
    from .tools import run

    theme = "dark" if dark else "default"
    scale = ["-s", "2"] if fmt == "png" else []
    run([*command, "-q", "-i", "-", "-o", out, "-t", theme, "-b", "transparent", *scale], text.encode(), timeout)


def _plantuml(ctx, text, command, out, fmt, dark, ink, timeout):
    from .tools import run

    if "@start" not in text:
        text = f"@startuml\n{text}\n@enduml\n"
    text = re.sub(r"(?m)^(\s*@startuml.*)$", r"\1\nskinparam backgroundColor transparent", text)
    # Without a profile PlantUML lets a diagram read files and fetch URLs.
    profile = os.environ.get("PLANTUML_SECURITY_PROFILE", "SANDBOX")
    args = ["-pipe", f"-t{fmt}", "-charset", "UTF-8", *(["-darkmode"] if dark else [])]
    env = {"PLANTUML_SECURITY_PROFILE": profile, "JAVA_TOOL_OPTIONS": "-Djava.awt.headless=true"}
    data = run([*command, *args], text.encode(), timeout, env=env)
    if not data:
        raise ToolError("plantuml made no output")
    with open(out, "wb") as fp:
        fp.write(data)


_MATH = r"""\documentclass[12pt,border=2pt]{standalone}
\usepackage{amsmath,amssymb,xcolor}
\definecolor{ink}{HTML}{%s}
\begin{document}
\color{ink}$\displaystyle %s$
\end{document}
"""
# Displayed environments and their equivalents inside a formula.
_INNER = {"align": "aligned", "alignat": "aligned", "gather": "gathered", "multline": "gathered", "flalign": "aligned",
          "eqnarray": "aligned", "equation": None, "displaymath": None, "math": None}  # fmt: skip


def math_body(text):
    """Rewrite display math so that it can be set at its natural size."""
    text = re.sub(r"\\(?:label|tag\*?)\{[^{}]*\}|\\(?:nonumber|notag)\b", "", text)

    def swap(m):
        inner = _INNER.get(m[2], m[2] + m[3])
        return m[1] + "{" + inner + "}" if inner else ""

    text = re.sub(r"(\\(?:begin|end))\{(\w+)(\*?)\}", swap, text)
    return "\n".join(line for line in text.split("\n") if line.strip())


def _math(ctx, text, command, out, fmt, dark, ink, timeout):
    import tempfile

    from .tools import run

    engine = ctx.cfg["typeset.pdf_engine"]
    with tempfile.TemporaryDirectory(prefix="pager-math-") as temp:
        with open(os.path.join(temp, "m.tex"), "w") as fp:
            fp.write(_MATH % (ink.lstrip("#").upper(), math_body(text)))
        command = [engine, "-no-shell-escape", "-interaction=batchmode", "-halt-on-error", "m.tex"]
        try:
            run(command, timeout=timeout, cwd=temp)
        except ToolError as err:
            raise ToolError(f"{engine}: {tex_error(os.path.join(temp, 'm.log')) or err}") from None
        run(["pdftocairo", "-svg", os.path.join(temp, "m.pdf"), out])


def tex_error(path):
    """The first error reported in a TeX log file."""
    try:
        with open(path, errors="replace") as fp:
            for line in fp:
                if line.startswith("! "):
                    return line[2:].strip()
    except OSError:
        pass
    return None
