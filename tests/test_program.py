"""Tests of the whole program in a pseudo-terminal."""

import os
import re
import shutil
import subprocess
import sys
import time

import pytest


def numbers(tmp_path, count=100, name="n.txt"):
    path = tmp_path / name
    path.write_text("".join(f"line {i}\n" for i in range(1, count + 1)))
    return path


def test_moves_like_less(pager, tmp_path):
    p = pager(numbers(tmp_path)).wait("line 1")
    assert p.lines[0] == "line 1" and p.lines[10] == "line 11"
    p.press("j")
    assert p.lines[0] == "line 2"
    p.press("5", "j")
    assert p.lines[0] == "line 7"
    p.press("k", " ")
    assert p.lines[0] == "line 16"
    p.press("G")
    assert p.lines[10] == "line 100" and "END" in p.status
    p.press("5", "0", "g")
    assert p.lines[0] == "line 50"
    p.press("\x1bv")
    assert p.lines[0] == "line 40"
    p.press("m", "a", "g", "'", "a")
    assert p.lines[0] == "line 40"
    p.press("5", "0", "%")
    assert p.lines[0] == "line 51"
    p.press("q")
    assert p.finish() == 0


def test_kitty_key_encoding(pager, tmp_path):
    p = pager(numbers(tmp_path)).wait("line 1")
    p.press("\x1b[118;5u")  # C-v
    assert p.lines[0] == "line 11"
    p.press("\x1b[118;3u")  # M-v
    assert p.lines[0] == "line 1"


def test_search(pager, tmp_path):
    p = pager(numbers(tmp_path)).wait("line 1")
    p.press("/", "line 5\\d", "\r")
    assert any(x == "line 50" for x in p.lines)
    p.press("n", "n", "N")
    assert "line 51" in p.lines
    p.press("/", "absent", "\r")
    assert "No match" in p.status
    p.press("/", "line 100", "\r")
    assert "line 100" in p.lines and "END" in p.status
    p.press("?", "line 7$", "\r")
    assert "line 7" in p.lines


def test_fuzzy_search_then_step(pager, tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("\n".join(["x"] * 30 + ["config_load a"] + ["x"] * 30 + ["config_load b"] + ["x"] * 30))
    p = pager(path).wait("x")
    p.press("\x13", "cfgld").wait("config_load a")
    assert "Fuzzy search: cfgld" in p.status
    p.press("\x1b").wait(lambda p: "f.txt" in p.status)
    p.press("n").wait("config_load b")
    p.press("N").wait("config_load a")
    # C-g returns to where the search began.
    p.press("g", "\x13", "cfgld").wait("config_load a")
    p.press("\x07")
    assert "config_load" not in p.text


def test_markdown_with_kitty_protocols(pager, tmp_path):
    from PIL import Image

    Image.new("RGB", (64, 64), "red").save(tmp_path / "i.png")
    (tmp_path / "a.md").write_text("# Big\n\n![i](i.png)\n\nend\n")
    p = pager("a.md", graphics=True, text_size=True, rows=20).wait("end")
    p.wait(lambda p: any(g.startswith("a=p") for g in p.graphics))
    assert p.sized[-1][1] == "Big" and "s=2" in p.sized[-1][0]
    assert any(g.startswith("a=t") for g in p.graphics)
    p.press("q")
    assert p.finish() == 0
    assert p.graphics[-1].startswith("a=d")


def test_watch_keeps_place(pager, tmp_path):
    path = tmp_path / "w.md"
    paras = [f"para {i}" for i in range(50)]
    path.write_text("\n\n".join(paras))
    p = pager("--watch", path).wait("para 0")
    p.press("2", "0", "j")
    top = p.lines[0]
    path.write_text("\n\n".join(["new", "lines", *paras[:30], "changed", *paras[30:]]))
    time.sleep(1.2)
    p.pump()
    assert p.lines[0] == top
    p.press("g").wait("new")


def test_resize_keeps_place(pager, tmp_path):
    path = tmp_path / "r.md"
    path.write_text("\n\n".join(f"P{i} " + "word " * 30 for i in range(40)))
    p = pager(path).wait("P0")
    p.press("/", "P20", "\r").wait("P20")
    p.resize(40, 14)
    p.wait("P20")


def test_streams_standard_input(pager):
    script = "import sys,time\nfor i in range(10**9): print('n', i, flush=i < 100)"
    with subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE) as feed:
        p = pager(stdin=feed.stdout).wait("n 5")
        p.press(" ").wait("n 15")
        p.press("q")
        assert p.finish() == 0
        feed.stdout.close()
        feed.kill()


def test_quit_if_one_screen(pager, tmp_path):
    p = pager("-F", numbers(tmp_path, 3))
    assert p.finish() == 0 and "line 3" in p.text and b"?1049h" not in p.raw
    q = pager("-F", numbers(tmp_path, 50)).wait("line 1")
    q.press("q")
    assert q.finish() == 0


def test_chop_and_scroll(pager, tmp_path):
    path = tmp_path / "wide.txt"
    path.write_text("abcdefghij" * 20 + "\nnext\n")
    p = pager("-S", path).wait("next")
    assert p.lines[1] == "next"
    p.press("\x1b[C")
    assert p.lines[0].startswith("abcdefghij"[30 % 10 :])
    p.press("-", "S")
    assert p.lines[1] != "next"


def test_files_and_start_commands(pager, tmp_path):
    a, b = numbers(tmp_path, 100, "a.txt"), numbers(tmp_path, 5, "b.txt")
    p = pager("+/line 33", a, b).wait("line 33")
    p.press(":", "n").wait("b.txt")
    p.press(":", "p").wait("line 33")
    q = pager("+G", a).wait("line 100")
    q.press("h").wait("Key bindings")
    q.press("q").wait("line 100")


def test_no_color(pager, tmp_path):
    path = tmp_path / "a.py"
    path.write_text("def f(): return 'x'  # c\n")
    p = pager(path).wait("def f")
    assert b"38;2;" in p.raw
    for args, env in ((["--no-color"], {}), ([], {"NO_COLOR": "1"})):
        q = pager(*args, path, env=env).wait("def f")
        assert not re.search(rb"\x1b\[[\d;]*[34]8;", q.raw)


def test_content_can_not_drive_the_terminal(pager, tmp_path):
    path = tmp_path / "evil.md"
    path.write_text("a\x1b]0;owned\x07b [l](http://x/\x1b]0;z\x07)\n\n```\n\x1b[2J\n```\n")
    p = pager("-t", "markdown", path).wait("a^[")
    assert b"\x1b]0;" not in p.raw and b"\x1b[2J" not in p.raw


def run(*args, input=b"", **env):
    return subprocess.run(
        [sys.executable, "-m", "pager", *map(str, args)], input=input, capture_output=True, env={**os.environ, **env}
    )


def test_acts_as_cat_without_a_terminal(tmp_path):
    data = b"\x1b[31mraw\x1b[m \xff\n"
    assert run(input=data).stdout == data
    path = tmp_path / "x.md"
    path.write_text("# hi\n")
    assert run(path).stdout == b"# hi\n"


def test_print(tmp_path):
    path = tmp_path / "x.md"
    path.write_text("# hi\n\n*there*\n")
    out = run("--print", path).stdout.decode()
    assert "hi" in out and "#" not in out and "38;" not in out
    assert "38;2;" in run("--print", "--color", "always", path).stdout.decode()


def test_errors(tmp_path):
    result = run("nope.txt")
    assert result.returncode == 1 and b"No such file" in result.stderr
    assert b"Traceback" not in run("--set", "x=1", "a").stderr


@pytest.mark.skipif(not shutil.which("emacs"), reason="needs emacs")
def test_emacs_daemon(tmp_path):
    path = tmp_path / "a.el"
    path.write_text('(defun f () "Doc." (message "hi")) ; note\n')
    try:
        out = run("--print", "--color=always", "--highlighter=emacs", path).stdout.decode()
        assert "38;2;" in out and "defun" in out
        assert run("emacs", "status").returncode == 0
        org = tmp_path / "a.org"
        org.write_text('#+macro: m (eval (make-directory "' + str(tmp_path / "bad") + '"))\n* Head\n{{{m}}} text\n')
        out = run("--print", "-P", "emacs", org).stdout.decode()
        assert "Head" in out and "text" in out and not (tmp_path / "bad").exists()
    finally:
        assert b"stopped" in run("emacs", "stop").stdout
    assert run("emacs", "status").returncode == 1


@pytest.mark.skipif(not (shutil.which("pandoc") and shutil.which("pdflatex")), reason="needs pandoc and LaTeX")
def test_typeset(pager, tmp_path):
    (tmp_path / "a.md").write_text("# Hello\n\nWorld.\n")
    p = pager("-T", "a.md", graphics=True).wait("Making the pdf view")
    p.wait(lambda p: any(g.startswith("a=p") for g in p.graphics), 60)
    p.press("V").wait("World.")


def picture(path, color="red"):
    from PIL import Image

    Image.new("RGB", (64, 64), color).save(path)


@pytest.mark.parametrize("name", ["a.md", "a.pdf"])
def test_images_survive_repaint_and_resize(pager, tmp_path, name):
    from PIL import Image

    picture(tmp_path / "i.png")
    (tmp_path / "a.md").write_text("![i](i.png)\n\nend\n")
    Image.new("RGB", (200, 100), "blue").save(tmp_path / "a.pdf")
    p = pager(name, graphics=True, rows=30).wait(lambda p: p.visible == 1)
    for action in (lambda: p.press("\x0c"), lambda: p.press("r"), lambda: p.press("R"), lambda: p.resize(50, 24)):
        action()
        p.pump(0.4)
        p.wait(lambda p: p.visible == 1)
        assert not p.errors
    p.press("h").wait("Key bindings").wait(lambda p: p.visible == 0)
    p.press("q").wait(lambda p: p.visible == 1)


@pytest.fixture
def web(tmp_path):
    """A web server for a folder, with the list of paths asked for."""
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    asked = []

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            super().do_GET()

        def log_message(self, *args):
            pass

    folder = tmp_path / "web"
    folder.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield folder, f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


def test_download_images(pager, tmp_path, web):
    folder, url, asked = web
    for name, color in (("a.png", "red"), ("b c.JPG", "blue"), ("page", "green")):
        picture(folder / "x.png", color)
        (folder / name).write_bytes((folder / "x.png").read_bytes())
    (folder / "bad.png").write_text("not an image")
    text = f"![shown]({url}/a.png?v=1)\n\nsee [link](<{url}/b c.JPG>) here\n\n[page]({url}/page)\n\n![broken]({url}/bad.png)\n"
    (tmp_path / "a.md").write_text(text)
    p = pager("a.md", graphics=True, rows=40).wait("[shown]")
    assert asked == [] and p.visible == 0
    p.press("D").wait(lambda p: p.visible == 2)
    p.wait("not an image")
    assert "see link here" in p.text and "[shown]" not in p.text and "[broken]" in p.text
    assert sorted(asked) == ["/a.png?v=1", "/b%20c.JPG", "/bad.png"]
    # The failed one is tried again, those shown are not.
    p.press("D").wait(lambda p: asked.count("/bad.png") == 2)
    assert len(asked) == 4
    # Another run finds them in the cache.
    q = pager("a.md", graphics=True, rows=40).wait("[shown]")
    q.press("D").wait(lambda p: p.visible == 2)
    assert asked.count("/a.png?v=1") == 1


def test_status_shows_line_or_page(pager, tmp_path):
    from PIL import Image

    p = pager(numbers(tmp_path)).wait("1/100  0%")
    p.press("5", "0", "g").wait("50/100  49%")
    p.press("G").wait("90/100  END")
    pages = [Image.new("RGB", (200, 280), c) for c in ("red", "green", "blue")]
    pages[0].save(tmp_path / "p.pdf", save_all=True, append_images=pages[1:])
    q = pager("p.pdf", graphics=True, rows=30).wait("1/3  0%")
    q.press("2", "g").wait("2/3")
    q.press("G").wait("3/3  END")
    q.press("=").wait("page 3 of 3")


def test_status_of_a_stream_has_no_final_total(pager):
    with subprocess.Popen(["sh", "-c", "seq 1 100; sleep 30"], stdout=subprocess.PIPE, start_new_session=True) as feed:
        pager(stdin=feed.stdout).wait("1/100+")
        os.killpg(feed.pid, 9)


def test_status_learns_the_total_of_a_long_file(pager, tmp_path):
    pager(numbers(tmp_path, 200_000)).wait("1/200000  0%")


def test_status_of_binary_content(pager, tmp_path):
    (tmp_path / "b.bin").write_bytes(bytes(range(256)) * 10)
    pager("b.bin").wait("1/160  0%").press("G").wait("END")


def test_short_help_everywhere():
    from pager.cli import main

    def commands(group, *path):
        yield path
        for name, command in getattr(group, "commands", {}).items():
            yield from commands(command, *path, name)

    from click.testing import CliRunner

    found = list(commands(main))
    assert ("config", "set") in found and ("view",) in found
    for path in found:
        short, long = (CliRunner().invoke(main, [*path, option]) for option in ("-h", "--help"))
        assert short.exit_code == 0 and "-h, --help" in short.output, path
        assert short.output == long.output


def test_short_help_from_the_shell(tmp_path):
    for args in (["-h"], [numbers(tmp_path), "-h"], ["-S", "-h"]):
        result = run(*args)
        assert result.returncode == 0 and b"-h, --help" in result.stdout
    # In LESS it keeps the meaning that less gives it.
    assert run("--print", numbers(tmp_path, 2), LESS="-h5 -R").stdout == b"line 1\nline 2\n"
