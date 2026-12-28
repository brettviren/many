"""Syntax highlighting.

Engines turn source text into lines of ``[token, text]`` pairs, where tokens
are the names that themes style (see `pager.theme`).  Results do not depend on
a theme, so they can be cached.  External engines write ANSI text instead, and
their lines hold one ``["ansi", text]`` pair.
"""

from ..errors import PagerError, ToolError


def engines(cfg):
    return ["pygments", "emacs", *cfg.table("highlight.commands")]


def engine_for(cfg, lang):
    return cfg.table("highlight.languages").get(lang) or cfg["highlight.engine"]


def cached(ctx, text, lang, engine=None):
    """Tokens if they are available without work, else None."""
    if not lang:
        return plain(text)
    return ctx.cache.get_json(_key(ctx, text, lang, engine or engine_for(ctx.cfg, lang)))


def _key(ctx, text, lang, engine):
    from ..cache import digest

    command = ctx.cfg.table("highlight.commands").get(engine, "")
    return digest("tokens", engine, command, lang, text)


def tokens(ctx, text, lang, engine=None):
    """Highlight `text`, falling back to plain text if an engine fails."""
    if not lang:
        return plain(text)
    engine = engine or engine_for(ctx.cfg, lang)
    key = _key(ctx, text, lang, engine)
    result = ctx.cache.get_json(key)
    if result is not None:
        return result
    try:
        result = _run(ctx, text, lang, engine)
    except ToolError as err:
        ctx.warn(str(err))
        result = _run(ctx, text, lang, "pygments") if engine != "pygments" else plain(text)
        return result
    ctx.cache.put_json(key, result)
    return result


def _run(ctx, text, lang, engine):
    if engine == "pygments":
        from .native import highlight

        return highlight(text, lang)
    if engine == "emacs":
        from .. import emacs

        return emacs.Client(ctx.cfg).highlight(text, lang)
    command = ctx.cfg.table("highlight.commands").get(engine)
    if command is None:
        raise PagerError(f"unknown highlighter {engine!r}; available: {', '.join(engines(ctx.cfg))}")
    from ..tools import run

    out = run([a.replace("{lang}", lang) for a in command], input=text.encode(), timeout=20).decode("utf-8", "replace")
    lines = out.split("\n")
    count = text.count("\n") + 1
    lines = lines[:count] + [""] * (count - len(lines))
    return [[["ansi", line]] for line in lines]


def plain(text):
    return [[["text", line]] for line in text.split("\n")]
