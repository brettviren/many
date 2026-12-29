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


def export(ctx, text, engine, fmt):
    """Draw a diagram for use elsewhere, as "svg" or "png", and return the path.

    It has the colors that its program chooses, on white, and not our theme's.
    """
    from . import images
    from .cache import digest

    if fmt == "svg":
        return render(ctx, text, engine, "svg", plain=True)
    # Go by SVG, as the view does, unless the user has reason not to.
    path = render(ctx, text, engine, plain=True)
    with open(path, "rb") as fp:
        key = digest("export", fp.read())

    def make(out):
        source = path
        if path.endswith(".svg"):
            width = images.probe(path)[0] * (4 if engine == "math" else 2)
            source = images.to_png(ctx.cache, path, min(round(width), 8000))
        images.flatten(source, out)

    return ctx.cache.file(key, ".png", make)


def render(ctx, text, engine, fmt=None, plain=False):
    """Draw a diagram and return the path of an SVG or PNG file.

    A `plain` one does not follow the colors of the theme and terminal.
    """
    from .cache import digest

    cfg = ctx.cfg
    dark = ctx.theme.variant == "dark" and not plain
    ink = None if plain else ctx.foreground
    fmt = fmt or cfg["diagram.format"]
    command = [] if engine == "math" else cfg[f"diagram.{engine}"]
    colors = mermaid_colors(ctx.theme, ink) if engine == "mermaid" and not plain else ""
    key = digest("diagram", engine, command, fmt, dark, ink, colors, cfg["typeset.pdf_engine"], text)
    make = globals()["_" + engine]
    suffix = ".svg" if fmt == "svg" or engine == "math" else ".png"
    timeout = cfg["diagram.timeout"]
    return ctx.cache.file(key, suffix, lambda out: make(ctx, text, command, out, suffix[1:], dark, ink, timeout))


def _dot(ctx, text, command, out, fmt, dark, ink, timeout):
    from .tools import run

    # Defaults that colours set in the source override.
    style = []
    if ink:
        style = ["-Gbgcolor=transparent"]
        style += [f"-{part}{name}={ink}" for part in "GNE" for name in ("color", "fontcolor")]
    style += [f"-{part}fontname=sans-serif" for part in "GNE"]
    run([*command, f"-T{fmt}", *style, "-o", out], text.encode(), timeout, cwd=ctx.folder)


def mermaid_colors(theme, ink):
    """Mermaid theme variables that follow our color theme."""

    def named(name, dark, light):
        color = theme.palette.get(name, "")
        # The theme may name one of the terminal's colors, unknown to us.
        return color if color.startswith("#") else dark if theme.variant == "dark" else light

    blue = named("blue", "#7fb0f5", "#1f5fc4")
    accents = [
        blue,
        named("green", "#9ccc7c", "#3a7418"),
        named("orange", "#eda268", "#a8500a"),
        named("purple", "#c39af0", "#7d3cc0"),
        named("teal", "#6cc7c1", "#0d7377"),
        named("red", "#f07a86", "#c0283c"),
        named("yellow", "#e6c27a", "#856000"),
    ]
    ground, fill, deep = (theme.palette[k] for k in ("ground", "shade2", "shade3"))
    colors = dict.fromkeys(
        ("textColor", "lineColor", "primaryTextColor", "titleColor", "actorTextColor", "noteTextColor"), ink
    )
    colors.update(dict.fromkeys(("pieTitleTextColor", "pieLegendTextColor"), ink), pieSectionTextColor=ground)
    colors.update(dict.fromkeys(("primaryColor", "actorBkg", "mainBkg"), fill), noteBkgColor=deep, secondaryColor=deep)
    colors.update(dict.fromkeys(("primaryBorderColor", "actorBorder", "noteBorderColor"), blue))
    colors.update({f"pie{n}": accents[(n - 1) % len(accents)] for n in range(1, 13)}, pieOpacity="1")
    colors.update(background="transparent", tertiaryColor=named("shade1", ground, ground), edgeLabelBackground=ground)
    # Fonts listed by default include some whose digits come out badly spaced.
    colors["fontFamily"] = "sans-serif"
    return colors


def _mermaid(ctx, text, command, out, fmt, dark, ink, timeout):
    import json

    from .tools import run

    theme = "dark" if dark else "default"
    if os.path.basename(command[-1]) != "mmdr":
        # The JavaScript program, or one that takes the same options.
        scale = ["-s", "2"] if fmt == "png" else []
        ground = "transparent" if ink else "white"
        run([*command, "-q", "-i", "-", "-o", out, "-t", theme, "-b", ground, *scale], text.encode(), timeout)
        return
    if not ink:
        run([*command, "-i", "-", "-o", out, "-e", fmt, "-t", theme], text.encode(), timeout)
        return
    config = out + ".json"
    try:
        with open(config, "w", encoding="utf-8") as fp:
            json.dump({"themeVariables": mermaid_colors(ctx.theme, ink)}, fp)
        run([*command, "-i", "-", "-o", out, "-e", fmt, "-t", theme, "-c", config], text.encode(), timeout)
    finally:
        if os.path.exists(config):
            os.unlink(config)


def _plantuml(ctx, text, command, out, fmt, dark, ink, timeout):
    from .tools import run

    if "@start" not in text:
        text = f"@startuml\n{text}\n@enduml\n"
    if ink:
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
            fp.write(_MATH % ((ink or "#000000").lstrip("#").upper(), math_body(text)))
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
