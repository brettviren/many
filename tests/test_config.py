import tomllib

import pytest
from click.testing import CliRunner

from pager import cli, config
from pager.errors import PagerError
from pager.keys import COMMANDS, Keymap, normalize
from pager.theme import Theme, available


def write(tmp_path, name, text):
    folder = tmp_path / "config" / "pager"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)


def test_layers(tmp_path, monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "box.example.org")
    write(tmp_path, "config.toml", '[theme]\nname = "ansi"\n[document]\nmax_width = 50\n[keys]\nx = "quit"\n')
    write(tmp_path, "box.toml", "document.max_width = 60\n")
    cfg = config.load(overrides=["document.margin=5", "pipelines.markdown=pdf"])
    assert (cfg["theme.name"], cfg["document.max_width"], cfg["document.margin"]) == ("ansi", 60, 5)
    assert cfg.table("keys") == {"x": "quit"} and cfg.table("pipelines") == {"markdown": "pdf"}
    assert cfg.origins["document.max_width"].endswith("box.toml")


def test_bad_values(tmp_path):
    write(tmp_path, "config.toml", 'nope = 1\n[theme]\nvariant = "blue"\n[image]\nupscale = 2\n')
    cfg = config.load()
    assert len(cfg.problems) == 2 and cfg["image.upscale"] == 2.0 and cfg["theme.variant"] == "auto"
    with pytest.raises(PagerError):
        config.load(overrides=["theme.variant=blue"])
    write(tmp_path, "config.toml", "= broken")
    with pytest.raises(PagerError, match="config.toml"):
        config.load()


def test_defaults_are_valid():
    for name, opt in config.OPTIONS.items():
        assert config.check_value(name, opt.default) == opt.default


def test_set_and_unset_keep_comments(tmp_path):
    write(tmp_path, "config.toml", "# mine\n[theme]\nname = 'ansi' # nice\n")
    run = lambda *a: CliRunner().invoke(cli.main, ["config", *a], catch_exceptions=False)  # noqa: E731
    assert run("set", "document.max_width", "70").exit_code == 0
    run("set", "keys.C-x", "quit")
    run("set", "theme.variant", "dark")
    text = (tmp_path / "config" / "pager" / "config.toml").read_text()
    assert "# mine" in text and "# nice" in text
    assert tomllib.loads(text) == {
        "theme": {"name": "ansi", "variant": "dark"},
        "document": {"max_width": 70},
        "keys": {"C-x": "quit"},
    }
    run("unset", "document.max_width")
    assert config.load()["document.max_width"] == 100
    with pytest.raises(PagerError, match="did you mean theme.name"):
        run("set", "theme.nam", "x")


@pytest.mark.parametrize("name", ["default", "ansi", "gruvbox", "solarized"])
@pytest.mark.parametrize("variant", ["dark", "light"])
def test_themes_are_complete(name, variant):
    assert name in available()
    theme = Theme(name, variant)
    for element in theme._document:
        theme.document(element)
    for token in ("keyword", "class", "string.escape", "operator.word"):
        assert theme.code("python", token).fg is not None


def test_keys():
    assert normalize("ESC v") == ("M-v",) and normalize("C-x C-c") == ("C-x", "C-c")
    default = Keymap()
    assert set(default.map.values()) == set(COMMANDS)
    mine = Keymap({"C-c": "quit", "q": "", "z": "nonsense"})
    assert mine.map[("C-c",)] == "quit" and ("q",) not in mine.map
    assert ("C-c", "C-n") not in mine.map and len(mine.problems) == 1


@pytest.mark.parametrize(
    "less,want",
    [
        ("FRX", ["-F", "-X"]),
        ("-ix8RmPm Manual page ls(1) %lt?FS", ["-i"]),
        ("-Ps%f$S", ["-S"]),
        ("-S --no-init", ["-S", "--no-init"]),
        ("", []),
    ],
)
def test_less_variable(less, want):
    assert cli.less_flags(less) == want


def test_completion_lists_dynamic_words(monkeypatch):
    def complete(words, incomplete):
        from click.shell_completion import ShellComplete

        return [i.value for i in ShellComplete(cli.main, {}, "pager", "X").get_completions(words, incomplete)]

    assert "gruvbox" in complete(["--theme"], "")
    assert "config" in complete([], "co")
    assert "--theme" in complete(["file.md"], "--th")
    assert "highlight.engine" in complete(["config", "set"], "high")
    assert "pygments" in complete(["config", "set", "highlight.engine"], "")
    assert "pdf" in complete(["--pipeline"], "p")
