"""The command line."""

import os
import re
import sys

import click

from . import __version__, config
from .errors import PagerError

# less options with no meaning here.  Those in the second set take a value.
_IGNORED = "aABcCdeEfgGJKLmMnqQrRuUwW"
_IGNORED_ARG = "bjkoOyz"
_HELP = ("-h", "--help")  # unlike less, where -h takes a number


def complete_with(function):
    """A Click completion callback listing words from ``function()``."""

    def complete(ctx, param, incomplete):
        try:
            words = list(function())
        except Exception:
            return []
        return [w for w in words if w.startswith(incomplete)]

    return complete


def _all_types():
    from .detect import known_types
    from .highlight.native import languages

    return sorted({*known_types(), *languages()})


def _all_pipelines():
    from .pipeline import PIPELINES

    cfg = config.load()
    return sorted({n for p in PIPELINES.values() for n in p} | set(cfg.table("custom_pipelines")))


def _themes():
    from .theme import available

    return sorted(available())


def _engines():
    from .highlight import engines

    return engines(config.load())


def _config_keys():
    return [*config.OPTIONS, *(f"{t}." for t in config.TABLES)]


def _complete_set(ctx, param, incomplete):
    from click.shell_completion import CompletionItem

    name, eq, part = incomplete.partition("=")
    if not eq:
        return [CompletionItem(k + "=") for k in config.OPTIONS if k.startswith(incomplete)]
    return [f"{name}={v}" for v in _values_of(name) if v.startswith(part)]


def _values_of(name):
    opt = config.OPTIONS.get(name)
    if name == "theme.name":
        return _themes()
    if name == "highlight.engine":
        return _engines()
    if opt is None:
        return []
    return list(opt.choices or ()) or (["true", "false"] if opt.kind is bool else [])


def _complete_value(ctx, param, incomplete):
    return [v for v in _values_of(ctx.params.get("key") or "") if v.startswith(incomplete)]


class DefaultGroup(click.Group):
    """A group whose arguments mean `view` unless they begin with a command."""

    def parse_args(self, ctx, args):
        own = {*_HELP, "--version"}
        if args and args[0] not in self.commands and args[0] not in own:
            args = ["view", *args]
        elif not args and not ctx.resilient_parsing:
            args = ["view"]
        return super().parse_args(ctx, args)

    def shell_complete(self, ctx, incomplete):
        from click.shell_completion import CompletionItem

        # The first word may be a command, a file or an option of `view`.
        found = super().shell_complete(ctx, incomplete)
        view = self.commands["view"]
        found += view.shell_complete(click.Context(view, info_name="view", parent=ctx), incomplete)
        if not incomplete.startswith("-"):
            found.append(CompletionItem(incomplete, type="file"))
        seen = set()
        return [f for f in found if not (f.value in seen or seen.add(f.value))]

    def format_help(self, ctx, formatter):
        view = self.commands["view"]
        view.format_help(click.Context(view, info_name=ctx.info_name, help_option_names=_HELP), formatter)
        self.format_commands(ctx, formatter)

    def format_commands(self, ctx, formatter):
        rows = [(n, c.get_short_help_str(70)) for n, c in sorted(self.commands.items()) if not c.hidden]
        with formatter.section("Commands"):
            formatter.write_dl(rows)
        formatter.write_paragraph()
        formatter.write_text("To view a file that has the name of a command, write it as ./NAME.")


# Commands inherit the names of the help option.
@click.group(cls=DefaultGroup, invoke_without_command=True, context_settings={"help_option_names": _HELP})
@click.version_option(__version__)
def main():
    """View files."""


def _config_options(command):
    for option in (
        click.option("--config", "config_file", type=click.Path(dir_okay=False), help="Read this configuration file only."),
        click.option("--no-config", is_flag=True, help="Ignore configuration files."),
        click.option(
            "--set", "overrides", multiple=True, metavar="KEY=VALUE", shell_complete=_complete_set,
            help="Override a configuration option. May be repeated.",
        ),
    ):  # fmt: skip
        command = option(command)
    return command


def _ignored_options(command):
    for letter in _IGNORED:
        command = click.option(f"-{letter}", f"ignored_{ord(letter)}", is_flag=True, hidden=True, expose_value=False)(
            command
        )
    for letter in _IGNORED_ARG:
        command = click.option(f"-{letter}", f"ignored_{ord(letter)}", hidden=True, expose_value=False)(command)
    return command


@main.command(hidden=True)
@click.argument("files", nargs=-1, type=click.Path())
@click.option(
    "-t",
    "--type",
    "kind",
    metavar="TYPE",
    shell_complete=complete_with(_all_types),
    help="Type or language of the content, instead of detecting it.",
)
@click.option(
    "-P",
    "--pipeline",
    metavar="NAME",
    shell_complete=complete_with(_all_pipelines),
    help="Pipeline to render with. See `many info FILE`.",
)
@click.option("-T", "--typeset", is_flag=True, help="Typeset to PDF and show its pages.")
@click.option("--theme", metavar="NAME", shell_complete=complete_with(_themes), help="Color theme.")
@click.option("--dark/--light", "dark", default=None, help="Theme variant, instead of asking the terminal.")
@click.option(
    "--highlighter", metavar="NAME", shell_complete=complete_with(_engines), help="Syntax highlighting engine."
)
@click.option("--color", type=click.Choice(["auto", "always", "never"]), help="When to use color.")
@click.option("--no-color", is_flag=True, help="Same as --color=never.")
@click.option("--diagrams", type=click.Choice(["image", "code", "both"]), help="How to show diagram code blocks.")
@click.option("--watch/--no-watch", default=None, help="Refresh when the file changes.")
@click.option("--print", "print_", is_flag=True, help="Write the rendered content to standard output and exit.")
@click.option("--width", type=click.IntRange(10, 1000), help="Width for --print.")
@click.option("--cache/--no-cache", "cache", default=None, help="Keep rendered results between runs.")
@click.option("--cache-dir", type=click.Path(file_okay=False), help="Folder of the cache.")
@click.option("-F", "--quit-if-one-screen", is_flag=True, help="Print and exit if the content fits the screen.")
@click.option("-X", "--no-init", is_flag=True, help="Do not use the alternate screen.")
@click.option("-S", "--chop-long-lines", is_flag=True, help="Chop long lines instead of wrapping them.")
@click.option("-N", "--line-numbers", is_flag=True, help="Number lines of text and code.")
@click.option("-i", "--ignore-case", is_flag=True, help="Ignore case in searches for lower case text.")
@click.option("-I", "--IGNORE-CASE", "ignore_all", is_flag=True, help="Ignore case in all searches.")
@click.option("-s", "--squeeze-blank-lines", is_flag=True, help="Show several blank lines as one.")
@click.option("-x", "--tabs", type=click.IntRange(1, 64), metavar="N", help="Columns between tab stops.")
@click.option("-p", "--pattern", help="Start at the first match of a pattern, as +/PATTERN.")
@click.option("--start", "starts", multiple=True, hidden=True)
@_config_options
@_ignored_options
def view(files, **o):
    """View FILES, which may be URLs, or standard input.

    Formats such as markdown, org and source code are detected and rendered.
    Common options of less are accepted, as are +G, +NUMBER and +/PATTERN to
    start at the end, at a line or at a match. Press h for help while viewing.
    """
    from .app import Options, view_files

    cfg = config.load(o["config_file"], not o["no_config"], o["overrides"])

    def put(name, value):
        if value is not None:
            cfg.set(name, value)

    put("theme.name", o["theme"])
    put("theme.variant", None if o["dark"] is None else "dark" if o["dark"] else "light")
    put("highlight.engine", o["highlighter"])
    put("diagram.show", o["diagrams"])
    put("watch", o["watch"])
    put("cache.enabled", o["cache"])
    put("cache.dir", o["cache_dir"])
    put("tab_width", o["tabs"])
    put("quit_if_one_screen", True if o["quit_if_one_screen"] else None)
    put("alternate_screen", False if o["no_init"] else None)
    put("wrap", False if o["chop_long_lines"] else None)
    put("line_numbers", True if o["line_numbers"] else None)
    put("search.case", "ignore" if o["ignore_all"] else "smart" if o["ignore_case"] else None)
    if o["highlighter"]:
        cfg.tables["highlight.languages"].clear()
    commands = list(o["starts"])
    if o["pattern"]:
        commands.append("/" + o["pattern"])
    opts = Options(
        type=o["kind"], pipeline=o["pipeline"], typeset=o["typeset"], print=o["print_"], width=o["width"],
        color="never" if o["no_color"] else o["color"], squeeze=o["squeeze_blank_lines"], commands=commands,
    )  # fmt: skip
    sys.exit(view_files(cfg, files, opts))


@main.command()
@click.argument("files", nargs=-1, required=True, type=click.Path())
@_config_options
def info(files, config_file, no_config, overrides):
    """Explain the detected type and the pipelines of FILES."""
    from .detect import detect
    from .pipeline import find_stage, missing, pipelines
    from .source import open_source

    cfg = config.load(config_file, not no_config, overrides)
    for path in files:
        source = open_source(path, cfg["url.timeout"])
        kind = detect(source, None, cfg.table("types"))
        click.echo(f"{path}: {kind.key}")
        click.echo(f"  because: {kind.why}")
        chosen = cfg.table("pipelines").get(kind.key)
        found = pipelines(cfg, kind.key)
        usable = [n for n, s in found.items() if not missing(cfg, s)]
        default = chosen if chosen in usable else next(iter(usable), None)
        for name, stages in found.items():
            lacking = missing(cfg, stages)
            note = f" (needs {', '.join(lacking)})" if lacking else " (default)" if name == default else ""
            click.echo(f"  pipeline {name}{note}")
            for stage in stages:
                click.echo(f"    {stage}: {find_stage(cfg, stage).doc}")


@main.command()
@click.argument("shell", required=False, type=click.Choice(["bash", "zsh", "fish"]))
def completions(shell):
    """Print shell completion code, for the current shell by default."""
    from click.shell_completion import get_completion_class

    shell = shell or os.path.basename(os.environ.get("SHELL", "bash"))
    cls = get_completion_class(shell)
    if cls is None:
        raise PagerError(f"no completion for {shell}; choose bash, zsh or fish")
    click.echo(cls(main, {}, "many", "_MANY_COMPLETE").source())


# Configuration


@main.group("config")
def config_():
    """View, explain and change the configuration."""


def _toml(value):
    import tomlkit

    return tomlkit.item(value).as_string()


def _known(key):
    if key not in config.OPTIONS and not any(key.startswith(t + ".") for t in config.TABLES):
        import difflib

        near = difflib.get_close_matches(key, config.OPTIONS, 1)
        raise PagerError(f"unknown option {key}" + (f"; did you mean {near[0]}?" if near else ""))


@config_.command("list")
@click.option("--changed", is_flag=True, help="Only settings that differ from the defaults.")
@_config_options
def config_list(changed, config_file, no_config, overrides):
    """List all settings with their values and origins."""
    cfg = config.load(config_file, not no_config, overrides)
    for name in config.OPTIONS:
        origin = cfg.origins.get(name)
        if origin or not changed:
            click.echo(f"{name} = {_toml(cfg[name])}" + (f"  # {origin}" if origin else ""))
    for table, values in cfg.tables.items():
        for key, value in values.items():
            origin = cfg.table_origins.get((table, key))
            if origin or not changed:
                click.echo(f"{table}.{_toml(key)} = {_toml(value)}" + (f"  # {origin}" if origin else ""))
    for problem in cfg.problems:
        click.echo(f"problem: {problem}", err=True)


@config_.command("get")
@click.argument("key", shell_complete=complete_with(_config_keys))
def config_get(key):
    """Print the value of KEY."""
    _known(key)
    cfg = config.load()
    if key in config.OPTIONS:
        click.echo(_toml(cfg[key]))
        return
    table = max((t for t in config.TABLES if key.startswith(t + ".")), key=len)
    value = cfg.table(table).get(key[len(table) + 1 :].strip('"'))
    if value is None:
        raise PagerError(f"{key} is not set")
    click.echo(_toml(value))


@config_.command("explain")
@click.argument("keys", nargs=-1, shell_complete=complete_with(_config_keys))
def config_explain(keys):
    """Describe options: all of them, or KEYS and options below them."""
    cfg = config.load()
    names = [n for n in config.OPTIONS if not keys or any(n == k or n.startswith(k.rstrip(".") + ".") for k in keys)]
    tables = [
        t
        for t in config.TABLES
        if not keys or any(t == k.rstrip(".") or t.startswith(k.rstrip(".") + ".") for k in keys)
    ]
    if not names and not tables:
        _known(keys[0])
    for name in names:
        opt = config.OPTIONS[name]
        click.echo(f"{name}\n    {opt.doc}")
        if opt.choices:
            click.echo(f"    Choices: {', '.join(opt.choices)}")
        click.echo(f"    Default: {_toml(opt.default)}")
        if name in cfg.origins:
            click.echo(f"    Now: {_toml(cfg[name])} from {cfg.origins[name]}")
    for table in tables:
        click.echo(f"[{table}]\n    {config.TABLES[table]}")


def _target(host):
    return config.host_files()[0] if host else config.main_file()


def _read_document(path):
    import tomlkit

    try:
        with open(path, encoding="utf-8") as fp:
            return tomlkit.load(fp)
    except FileNotFoundError:
        return tomlkit.document()
    except (OSError, tomlkit.exceptions.ParseError) as err:
        raise PagerError(f"{path}: {err}") from None


def _write_document(path, doc):
    import tomlkit

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    real = os.path.realpath(path)  # keep a symbolic link to a dotfiles repository
    temp = f"{real}.{os.getpid()}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as fp:
            tomlkit.dump(doc, fp)
        os.replace(temp, real)
    except OSError as err:
        raise PagerError(f"{path}: {err.strerror}") from None


def _steps(key):
    """Path of a key through TOML tables."""
    for table in sorted(config.TABLES, key=len, reverse=True):
        if key.startswith(table + ".") and key not in config.OPTIONS:
            return [*table.split("."), key[len(table) + 1 :].strip('"')]
    return key.split(".")


@config_.command("set")
@click.argument("key", shell_complete=complete_with(_config_keys))
@click.argument("value", shell_complete=_complete_value)
@click.option("--host", is_flag=True, help="Change the file for this host only.")
def config_set(key, value, host):
    """Set KEY to VALUE, a TOML value or a plain string."""
    import tomlkit

    _known(key)
    parsed = config.parse_value(value)
    if key in config.OPTIONS:
        if config.OPTIONS[key].kind is str and not isinstance(parsed, str):
            parsed = value
        parsed = config.check_value(key, parsed)
    path = _target(host)
    doc = _read_document(path)
    table = doc
    *folders, last = _steps(key)
    for name in folders:
        if name not in table:
            table[name] = tomlkit.table()
        table = table[name]
    table[last] = parsed
    _write_document(path, doc)
    click.echo(f"{key} = {_toml(parsed)}  # {path}")


@config_.command("unset")
@click.argument("key", shell_complete=complete_with(_config_keys))
@click.option("--host", is_flag=True, help="Change the file for this host only.")
def config_unset(key, host):
    """Remove KEY from the configuration file."""
    path = _target(host)
    doc = table = _read_document(path)
    *folders, last = _steps(key)
    for name in folders:
        table = table.get(name, {})
    if last not in table:
        raise PagerError(f"{key} is not set in {path}")
    del table[last]
    _write_document(path, doc)


@config_.command("edit")
@click.option("--host", is_flag=True, help="Edit the file for this host only.")
def config_edit(host):
    """Open the configuration file in your editor."""
    path = _target(host)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    click.edit(filename=path)
    if os.path.exists(path):
        cfg = config.Config()
        cfg.load(path)
        for problem in cfg.problems:
            click.echo(problem, err=True)


@config_.command("path")
def config_path():
    """List configuration files in the order that they are read."""
    for path in (config.main_file(), *([] if os.environ.get("MANY_CONFIG") else config.host_files())):
        click.echo(path + ("" if os.path.exists(path) else "  (absent)"))


@config_.command("check")
def config_check():
    """Check the configuration and list the helper programs found."""
    from .keys import Keymap
    from .pipeline import PIPELINES, find_stage, pipelines
    from .theme import Theme
    from .tools import have

    cfg = config.load()
    problems = cfg.problems + Keymap(cfg.table("keys")).problems
    try:
        for variant in ("dark", "light"):
            Theme(cfg["theme.name"], variant)
        for kind in PIPELINES:
            for stages in pipelines(cfg, kind).values():
                for stage in stages:
                    find_stage(cfg, stage)
    except PagerError as err:
        problems.append(str(err))
    for problem in problems:
        click.echo(f"problem: {problem}")
    tools = ["pandoc", "latexmk", cfg["typeset.pdf_engine"], "typst", "pdftoppm", "mutool", "pdftotext", "rsvg-convert"]
    tools += [cfg["diagram.dot"][0], cfg["diagram.mermaid"][0], cfg["diagram.plantuml"][0], cfg["emacs.command"], "man"]
    for tool in dict.fromkeys(tools):
        click.echo(f"{'found' if have(tool) else 'absent':<7} {tool}")
    sys.exit(1 if problems else 0)


@config_.command("themes")
def config_themes():
    """List color themes and their files."""
    from .theme import available

    current = config.load()["theme.name"]
    for name, path in available().items():
        click.echo(f"{'*' if name == current else ' '} {name:<14} {path}")


@config_.command("keys")
def config_keys():
    """List key bindings."""
    from .keys import COMMANDS, Keymap

    keymap = Keymap(config.load().table("keys"))
    for command, (text, _) in COMMANDS.items():
        click.echo(f"{command:<20} {'  '.join(keymap.keys_of(command)):<34} {text}")


# Emacs


@main.group()
def emacs():
    """Manage the private Emacs daemon."""


@emacs.command("start")
def emacs_start():
    """Start the daemon if it is not running."""
    from .emacs import Client

    client = Client(config.load())
    click.echo(("started" if client.start() else "already running") + f": {client.socket}")


@emacs.command("stop")
def emacs_stop():
    """Stop the daemon."""
    from .emacs import stop

    click.echo("stopped" if stop(config.load()) else "not running")


@emacs.command("status")
def emacs_status():
    """Tell whether the daemon is running."""
    from .emacs import daemons

    found = daemons()
    for path in found:
        click.echo(f"running: {path}")
    if not found:
        click.echo("not running")
        sys.exit(1)


# Cache


@main.group()
def cache():
    """Inspect and clean the cache."""


def _cache():
    from .cache import Cache

    cfg = config.load()
    return Cache(os.path.expanduser(cfg["cache.dir"]) or None, True, cfg["cache.max_mb"])


@cache.command("info")
def cache_info():
    """Show the location and size of the cache."""
    store = _cache()
    rows, row_bytes, files, file_bytes = store.usage()
    click.echo(f"{store.folder}\n{rows} results, {row_bytes / 1e6:.1f} MB\n{files} files, {file_bytes / 1e6:.1f} MB")


@cache.command("prune")
def cache_prune():
    """Remove the least recently used entries beyond cache.max_mb."""
    click.echo(f"removed {_cache().prune()} entries")


@cache.command("clear")
def cache_clear():
    """Remove everything from the cache."""
    import shutil

    store = _cache()
    removed = store.prune(-1)
    shutil.rmtree(os.path.join(store.folder, "build"), ignore_errors=True)
    click.echo(f"removed {removed} entries")


# Start


_HONOURED = ("--quit-if-one-screen", "--no-init", "--chop-long-lines", "--ignore-case", "--squeeze-blank-lines")


def less_flags(text):
    """Options worth honouring from the LESS environment variable.

    Programs such as git and man set it for the pager that they start.
    """
    out, at = [], 0
    while at < len(text):
        if text.startswith("--", at):
            word = re.match(r"[^\s$]*", text[at:])[0]
            if word in _HONOURED:
                out.append(word)
            at += len(word)
            continue
        c = text[at]
        at += 1
        if c in "FXSNiIs":
            out.append("-" + c)
        elif c in "bhjxyz#":
            at += re.match(r"\s*[\d.,-]*", text[at:]).end()  # a number
        elif c in 'PDkoOptT"' or c == "+":
            at += re.match(r"[^$]*\$?", text[at:]).end()  # text, ended by a dollar sign
    return out


def expand(args):
    """Handle the parts of less's command line that Click can not express."""
    out, plain = [], False
    for arg in args:
        if arg == "--":
            plain = True
        if not plain and arg.startswith("+") and len(arg) > 1:
            out += ["--start", arg.lstrip("+")]
        else:
            out.append(arg)
    return out


def run(args):
    """Run the program, returning its exit status."""
    try:
        if "_MANY_COMPLETE" not in os.environ:
            named = bool(args) and (args[0] in main.commands or args[0] in (*_HELP, "--version"))
            if not named:
                args = ["view", *less_flags(os.environ.get("LESS", "")), *expand(args)]
        return main(args=args, prog_name="many", standalone_mode=False) or 0
    except PagerError as err:
        print(f"many: {err}", file=sys.stderr)
        return 2
    except click.ClickException as err:
        err.show()
        return err.exit_code
    except (click.Abort, KeyboardInterrupt):
        return 130
    except BrokenPipeError:
        # The reader of our output left.  Keep Python from complaining at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 0
