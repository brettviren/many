#!/usr/bin/env python3
"""Make the manual page many.1 from the program's own options, keys and settings.

Building a wheel runs this, see hatch_build.py, so it may import nothing beyond
the standard library, Click and the modules of many that need no more than that.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import click  # noqa: E402

from many import __version__, config  # noqa: E402
from many.cli import main as program  # noqa: E402
from many.keys import COMMANDS, Keymap  # noqa: E402

SUMMARY = "view documents, code, images and diagrams in the terminal"

DESCRIPTION = """\
`many` is a terminal pager in the manner of `less`(1) that renders documents, source code,
images and diagrams. The format of each _FILE_ is detected from its name and content. Without a
_FILE_, or where it is `-`, standard input is read. A _FILE_ may also be an `http`, `https` or
`file` URL, whose content can be of any of the formats.

It looks best in `kitty`(1), where it uses the graphics and text sizing protocols, and works in
other terminals with plainer output. When standard output is not a terminal, content passes
through unchanged unless `--print` is given.

The first word may instead be one of the commands below. To view a file that has the name of a
command, write it as `./`_NAME_."""

# What follows the options.  These are not options to Click, see cli.expand().
STARTS = [
    ("`+G`", "Start at the end."),
    ("`+`_NUMBER_", "Start at a line."),
    ("`+/`_PATTERN_", "Start at the first match of a pattern."),
]

LESS = """\
Other single letter options of `less`(1) are accepted and ignored."""

COMMANDS_TEXT = """\
All of them accept `--help`. Where noted, they accept `--config`, `--no-config` and `--set` as above."""

KEYS = """\
These are the default keys. `C-` is Control, `M-` is Alt or a preceding Escape, and `S-` is Shift.
Keys with a space between them are typed one after the other.
_N_ is a number typed before the key. The name in parentheses is for use in the `[keys]` table of
the configuration. `many config keys` lists the keys in effect."""

SETTINGS = """\
Settings are read from TOML files, where the part of a name before the dot is the table.
`--set` changes one for a single run and `many config set` changes it for good."""

ENVIRONMENT = [
    ("`LESS`", "Options for `less`, of which `F`, `X`, `S`, `N`, `i`, `I` and `s` are used."),
    ("`MANY_CONFIG`", "Configuration file to read in place of the usual ones."),
    ("`NO_COLOR`, `CLICOLOR`, `CLICOLOR_FORCE`", "Turn color off or on when `color` is `auto`."),
    ("`COLORTERM`, `TERM`", "Tell how many colors the terminal has."),
    ("`COLORFGBG`", "Tells a dark from a light terminal if it does not answer when asked."),
    ("`COLUMNS`, `LINES`", "Size to assume if the terminal does not tell."),
    ("`VISUAL`, `EDITOR`", "Editor to start from the viewer."),
    (
        "`XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, `XDG_RUNTIME_DIR`",
        "Folders that hold the `many` folder of each kind of file.",
    ),
]

FILES = [
    ("`~/.config/many/config.toml`", "Configuration."),
    ("`~/.config/many/`_HOSTNAME_`.toml`", "Configuration for one host, read after the other."),
    ("`~/.config/many/themes/`_NAME_`.toml`", "Color themes."),
    ("`~/.cache/many/`", "Rendered results, which may be removed at any time."),
    ("`~/.local/state/many/history`", "Earlier searches."),
]

STATUS = [
    ("0", "Success."),
    ("1", "A file could not be read or rendered, or a command such as `config check` found a problem."),
    ("2", "The command line or the configuration is wrong."),
    ("130", "Interrupted."),
]

EXAMPLES = [
    ("many README.md", "View a rendered file."),
    ("many -T paper.org", "Typeset it and view the pages."),
    ("many --watch notes.md", "Refresh as the file is saved."),
    ("many https://example.com/", "View a web page, or a URL of another format."),
    ("git log -p | many", "View the output of a program."),
    ("many --print --color=always --width 80 notes.md", "Write rendered text to standard output."),
    ("export PAGER=many", "Have other programs use it."),
]

SEE_ALSO = "`less`(1), `kitty`(1), `pandoc`(1), `dot`(1), `emacs`(1)"

_SPECIAL = {"\\": r"\e", "-": r"\-", "'": r"\(aq", "`": r"\(ga", "^": r"\(ha", "~": r"\(ti"}


def escape(text):
    return "".join(_SPECIAL.get(c, c) for c in text)


def bold(text):
    return rf"\fB{escape(text)}\fR"


def italic(text):
    return rf"\fI{escape(text)}\fR"


def inline(text):
    """Roff for text where `this` is bold and _THIS_ is italic."""
    out = []
    for part in re.split(r"(`[^`]+`|(?<![A-Za-z0-9])_[A-Z]+_)", text):
        if len(part) > 2 and part[0] == part[-1] and part[0] in "`_":
            out.append((bold if part[0] == "`" else italic)(part[1:-1]))
        else:
            out.append(escape(part))
    return "".join(out)


class Page:
    def __init__(self):
        self.lines = []

    def text(self, roff):
        """Add lines of text, none of which may be taken for a request."""
        self.lines += [r"\&" + line if line[:1] in (".", "'") else line for line in roff.split("\n") if line]

    def section(self, title, text=""):
        self.lines.append(f".SH {title}")
        self.paragraphs(text)

    def paragraphs(self, text):
        for i, part in enumerate(filter(None, text.split("\n\n"))):
            if i:
                self.lines.append(".PP")
            self.text(inline(part))

    def item(self, term, *parts):
        """A term, which is roff, and what it means."""
        self.lines.append(".TP")
        self.text(term)
        for i, part in enumerate(parts):
            if i:
                self.lines.append(".br")
            self.text(inline(part))

    def items(self, rows):
        for term, text in rows:
            self.item(inline(term), text)


def metavar(param, ctx):
    """Roff for the value of an option, or nothing for a flag."""
    if param.is_flag or param.count:
        return ""
    if isinstance(param.type, click.Choice):
        return "|".join(bold(str(c)) for c in param.type.choices)
    if isinstance(param.type, click.IntRange) and not param.metavar:
        return italic("N")
    return r"\fB=\fR".join(italic(p) for p in param.make_metavar(ctx).split("="))


def option_item(page, param, ctx):
    value = metavar(param, ctx)
    names = sorted([*param.opts, *param.secondary_opts], key=lambda n: n.startswith("--"))
    term = ", ".join(bold(n) for n in names)
    if value:
        term += (r"\fB=\fR" if names[-1].startswith("--") else " ") + value
    notes = [param.help or ""]
    if isinstance(param.type, click.IntRange):
        notes[0] += f" From {param.type.min} to {param.type.max}."
    page.item(term, *notes)


def options_of(command, ctx):
    return [p for p in command.get_params(ctx) if isinstance(p, click.Option) and not p.hidden]


def commands_of(group, path):
    """All visible commands below a group, with their full names."""
    for name, command in sorted(group.commands.items()):
        if command.hidden:
            continue
        if isinstance(command, click.Group):
            yield from commands_of(command, [*path, name])
        else:
            yield [*path, name], command


def arguments(command, ctx):
    out = []
    for param in command.params:
        if isinstance(param, click.Argument):
            if isinstance(param.type, click.Choice):
                word = "|".join(bold(str(c)) for c in param.type.choices)
            else:
                word = italic(param.name.upper())
            word += r"\ ..." if param.nargs == -1 else ""
            out.append(word if param.required else f"[{word}]")
    return out


def make():
    """The text of the page."""
    root = click.Context(program, info_name="many", help_option_names=["-h", "--help"])
    view = program.commands["view"]
    ctx = click.Context(view, info_name="many", parent=root)
    shared = {"config_file", "no_config", "overrides"}

    page = Page()
    page.lines += [
        r".\" Made by scripts/man.py.  Do not edit.",
        f'.TH MANY 1 "" "many {__version__}" "User Commands"',
    ]
    page.section("NAME")
    page.text(rf"many \- {escape(SUMMARY)}")

    page.section("SYNOPSIS")
    page.text(rf"{bold('many')} [{italic('OPTION')}\ ...] [{italic('FILE')}\ ...]")
    page.lines.append(".br")
    page.text(rf"{bold('many')} {italic('COMMAND')} [{italic('ARGUMENT')}\ ...]")

    page.section("DESCRIPTION", DESCRIPTION)

    page.section("OPTIONS")
    for param in options_of(view, ctx):
        option_item(page, param, ctx)
    for param in options_of(program, root):
        if param.name == "version":
            option_item(page, param, root)
    page.items(STARTS)
    page.lines.append(".PP")
    page.paragraphs(LESS)

    page.section("COMMANDS", COMMANDS_TEXT)
    for path, command in commands_of(program, ["many"]):
        inner = click.Context(command, info_name=path[-1], parent=root)
        found = [p for p in options_of(command, inner) if "--help" not in p.opts]
        own = [p for p in found if p.name not in shared]
        words = [bold(" ".join(path)), *(f"[{bold(p.opts[-1])}]" for p in own), *arguments(command, inner)]
        text = " ".join(command.help.split())
        if len(own) < len(found):
            text += " Accepts the configuration options."
        page.item(" ".join(words), text, *(f"`{p.opts[-1]}`: {p.help}" for p in own))

    page.section("KEYS", KEYS)
    keymap = Keymap()
    for name, (text, _) in COMMANDS.items():
        page.item(", ".join(bold(k) for k in keymap.keys_of(name)), f"{text} (`{name}`).")

    page.section("CONFIGURATION", SETTINGS)
    for name, opt in config.OPTIONS.items():
        # JSON is also TOML for the kinds of values that are defaults.
        notes = [f"Default: `{json.dumps(opt.default)}`"]
        if opt.choices:
            notes.insert(0, f"One of {', '.join(f'`{c}`' for c in opt.choices)}.")
        page.item(bold(name), opt.doc, " ".join(notes) + ".")
    page.lines.append(".PP")
    page.paragraphs("The names in these tables are yours to choose:")
    for name, text in config.TABLES.items():
        page.item(bold(f"[{name}]"), text)

    page.section("ENVIRONMENT")
    page.items(ENVIRONMENT)
    page.section("FILES")
    page.items(FILES)
    page.section("EXIT STATUS")
    page.items(STATUS)
    page.section("EXAMPLES")
    page.items((f"`{command}`", text) for command, text in EXAMPLES)
    page.section("SEE ALSO", SEE_ALSO)
    return "\n".join(page.lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("file", nargs="?", type=Path, help="file to write, instead of standard output")
    to = parser.parse_args().file
    if to:
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(make(), "utf-8")
    else:
        sys.stdout.write(make())


if __name__ == "__main__":
    main()
