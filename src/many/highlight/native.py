"""The in-process highlighter, built on Pygments' lexers."""

from functools import lru_cache

# Pygments token types to theme tokens.  Types inherit from their parents.
_NAMES = {
    "Token.Keyword": "keyword",
    "Token.Keyword.Constant": "keyword.constant",
    "Token.Keyword.Namespace": "keyword.import",
    "Token.Keyword.Type": "keyword.type",
    "Token.Name.Attribute": "attribute",
    "Token.Name.Builtin": "function.builtin",
    "Token.Name.Builtin.Pseudo": "variable.builtin",
    "Token.Name.Class": "class",
    "Token.Name.Constant": "constant",
    "Token.Name.Decorator": "decorator",
    "Token.Name.Entity": "string.escape",
    "Token.Name.Exception": "type",
    "Token.Name.Function": "function",
    "Token.Name.Label": "label",
    "Token.Name.Namespace": "namespace",
    "Token.Name.Tag": "tag",
    "Token.Name.Variable": "variable",
    "Token.Literal": "constant",
    "Token.Literal.Number": "number",
    "Token.Literal.String": "string",
    "Token.Literal.String.Doc": "string.doc",
    "Token.Literal.String.Escape": "string.escape",
    "Token.Literal.String.Interpol": "string.escape",
    "Token.Literal.String.Regex": "string.regex",
    "Token.Operator": "operator",
    "Token.Operator.Word": "operator.word",
    "Token.Punctuation": "punctuation",
    "Token.Comment": "comment",
    "Token.Comment.Preproc": "preproc",
    "Token.Comment.PreprocFile": "string",
    "Token.Comment.Special": "comment.special",
    "Token.Generic.Heading": "heading",
    "Token.Generic.Subheading": "subheading",
    "Token.Generic.Inserted": "inserted",
    "Token.Generic.Deleted": "deleted",
    "Token.Generic.Emph": "emphasis",
    "Token.Generic.Strong": "strong",
    "Token.Generic.Prompt": "prompt",
    "Token.Generic.Output": "output",
    "Token.Generic.Traceback": "traceback",
    "Token.Generic.Error": "error",
    "Token.Error": "text",  # often valid syntax that is newer than the lexer
}


@lru_cache(None)
def token_name(kind):
    while kind is not None:
        name = _NAMES.get(str(kind))
        if name:
            return name
        kind = kind.parent
    return "text"


def lexer(lang):
    from pygments.lexers import get_lexer_by_name
    from pygments.util import ClassNotFound

    try:
        return get_lexer_by_name(lang, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def languages():
    from pygments.lexers import LEXERS

    return sorted({alias for _, _, aliases, _, _ in LEXERS.values() for alias in aliases[:1]})


def highlight(text, lang):
    from . import plain

    lex = lexer(lang)
    if lex is None:
        return plain(text)
    lines, line = [], []
    for kind, value in lex.get_tokens(text):
        name = token_name(kind)
        first, *more = value.split("\n")
        if first:
            if line and line[-1][0] == name:
                line[-1][1] += first
            else:
                line.append([name, first])
        for part in more:
            lines.append(line)
            line = [[name, part]] if part else []
    lines.append(line)
    # Lexers may normalize line ends; views rely on one entry per source line.
    want = text.count("\n") + 1
    return lines[:want] + [[]] * (want - len(lines))
