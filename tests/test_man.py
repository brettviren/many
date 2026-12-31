"""The manual page."""

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import click
import pytest

from many import cli, config, keys

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("man_script", ROOT / "scripts/man.py")
man = importlib.util.module_from_spec(spec)
spec.loader.exec_module(man)


def plain(roff):
    """The text of a page without its markup."""
    roff = re.sub(r"\\f[BIR]|\\&", "", roff).replace(r"\ ", " ")
    for char, code in man._SPECIAL.items():
        roff = roff.replace(code, char)
    return roff


def test_covers_the_program():
    text = plain(man.make())
    for param in cli.main.commands["view"].params:
        if isinstance(param, click.Option) and not param.hidden:
            for name in (*param.opts, *param.secondary_opts):
                assert re.search(rf"^(.*, )?{re.escape(name)}\b", text, re.M), name
    for path, _ in man.commands_of(cli.main, ["many"]):
        assert "\n" + " ".join(path) in text
    for name in keys.COMMANDS:
        assert f"({name})." in text
    for name in config.OPTIONS:
        assert f"\n.TP\n{name}\n" in text
    for name in config.TABLES:
        assert f"\n.TP\n[{name}]\n" in text


def test_text_is_not_taken_for_requests():
    page = man.Page()
    page.item(man.inline("`'`"), "`.TH` it's a \\ and `~/x-y`")
    assert page.lines == [".TP", r"\fB\(aq\fR", r"\fB.TH\fR it\(aqs a \e and \fB\(ti/x\-y\fR"]
    page.text(".x\n'y")
    assert page.lines[-2:] == [r"\&.x", r"\&'y"]


@pytest.mark.skipif(not shutil.which("groff"), reason="needs groff")
def test_groff_has_no_complaints():
    done = subprocess.run(["groff", "-man", "-Tutf8", "-ww", "-z"], input=man.make(), capture_output=True, text=True)
    assert (done.returncode, done.stderr) == (0, "")
