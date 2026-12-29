"""Tests of selecting, copying and scrolling with the mouse."""

import io
import os
import shutil

import pytest
from PIL import Image

CODE = "def f(x):\n    if x:\n        return 1\n\n    return 2"
WHOLE = {"p": CODE, "c": CODE}


@pytest.fixture
def doc(pager, tmp_path):
    (tmp_path / "a.md").write_text(f"before\n\n```python\n{CODE}\n```\n\n> ```\n> quoted\n> ```\n\nafter\n")

    def start(*args, **kw):
        return pager(*args, "a.md", **{"rows": 24, **kw}).wait("after")

    return start


def test_button_copies_the_block(doc):
    p = doc()
    assert "python \u29c9 copy" in p.text
    p.mouse(("M", 0, *p.cell("copy"))).wait("Copied 5 lines")
    assert p.copied == WHOLE
    row = [n for n, line in enumerate(p.lines) if "copy" in line][1]
    p.mouse(("M", 0, p.lines[row].index("copy"), row)).wait("Copied 6 characters")
    assert p.copied["c"] == "quoted"


@pytest.mark.parametrize("where, which", [("primary", "p"), ("clipboard", "c")])
def test_choice_of_selection(doc, where, which):
    p = doc("--set", f"mouse.copy_to={where}")
    p.mouse(("M", 0, *p.cell("copy"))).wait("Copied")
    assert p.copied == {which: CODE}


def test_drag_selects_within_the_block(doc):
    p = doc()
    x, y = p.cell("if x")
    # Ends right of the text: neither padding nor the frame is copied.
    p.drag((x, y), (50, y + 1)).wait("Copied 2 lines")
    assert p.copied["p"] == "if x:\n        return 1"
    # The same upward.
    p.drag((50, y + 1), (x + 3, y), (x, y))
    assert p.copied["p"] == "if x:\n        return 1"
    p.drag((x, y), (x + 1, y)).wait("Copied 2 characters")
    assert p.copied["p"] == "if"
    # From the margin to far outside of the block.
    p.drag((0, y - 1), (59, 22)).wait("Copied 5 lines")
    assert p.copied == WHOLE


def test_selection_shows_until_the_next_click(doc):
    p = doc("--no-color")
    x, y = p.cell("if x")
    p.drag((x, y), (x + 1, y))
    assert [p.screen.buffer[y][c].reverse for c in range(x - 1, x + 3)] == [False, True, True, False]
    p.mouse(("M", 0, 0, 0), ("m", 0, 0, 0))
    assert not p.screen.buffer[y][x].reverse


def test_drag_from_prose_selects_anything(doc):
    p = doc("--no-color")
    p.mouse(("M", 0, *p.cell("before")), ("m", 0, *p.cell("before")))
    assert not p.copied
    (x, y), (_, end) = p.cell("efore"), p.cell("if x")
    p.drag((x, y), (59, end)).wait("Copied")
    text = p.copied["c"].split("\n")
    assert text[0] == "efore" and text[-1] == "       if x:" and " python\n" in p.copied["p"]
    assert "copy" not in p.copied["p"]
    assert not any(line.endswith(" ") for line in text)
    shown = [p.screen.buffer[end][c].reverse for c in range(16)]
    assert shown == [True] * 12 + [False] * 4
    # Upward, from below into the middle of the code.
    x, y = p.cell("2")
    p.drag(p.cell("after"), (x, y))
    assert p.copied["c"].startswith("2\n") and p.copied["c"].endswith("\n  a")


def test_drag_in_a_note_stays_there(pager, tmp_path):
    words = " ".join(f"word{i}" for i in range(20))
    (tmp_path / "a.md").write_text(f"before\n\n> [!tip]\n> {words}\n>\n> - item\n\nafter\n")
    p = pager("a.md", rows=20).wait("after")
    p.drag(p.cell("word0"), p.cell("after")).wait("Copied")
    assert p.copied["c"] == f"{words}\n\n\u2022 item"
    # From the bar at the left, past the start.
    p.drag((2, p.cell("item")[1]), (0, 0)).wait("Copied")
    assert p.copied["c"] == f"Tip\n{words}\n\n"


def test_drag_over_a_scaled_heading(pager, tmp_path):
    (tmp_path / "a.md").write_text("# Title\n\nend\n")
    p = pager("a.md", text_size=True).wait("end")
    p.drag((4, 0), (7, 1)).wait("Copied")
    assert p.copied["c"] == "it"


def test_drag_past_the_edge_scrolls(pager, tmp_path):
    code = "\n".join(f"row {i}" for i in range(60))
    (tmp_path / "a.md").write_text(f"```\n{code}\n```\n\nend\n")
    p = pager("a.md").wait("row 2")
    x, y = p.cell("row 2")
    p.mouse(("M", 0, x, y), ("M", 32, x, 11)).wait("row 59")
    p.mouse(("m", 0, x, 11)).wait("Copied")
    assert p.copied["c"].startswith("row 2\nrow 3\n") and "row 40" in p.copied["c"]


@pytest.mark.parametrize("args", [(), ("--set", "line_numbers=true"), ("-S",)])
def test_drag_in_a_code_file(pager, tmp_path, args):
    (tmp_path / "a.py").write_text("if x:\n\treturn '" + "long " * 20 + "'\nend\n")
    p = pager(*args, "a.py").wait("end")
    p.drag(p.cell("x:"), p.cell("end")).wait("Copied 3 lines")
    assert p.copied["p"] == "x:\n\treturn '" + "long " * 20 + "'\ne"


def test_wheel_scrolls(pager, tmp_path):
    (tmp_path / "n.txt").write_text("".join(f"line {i}\n" for i in range(1, 101)))
    p = pager("n.txt").wait("line 1")
    p.mouse(("M", 65, 1, 1), ("M", 65, 1, 1))
    assert p.lines[0] == "line 7"
    p.mouse(("M", 64, 1, 1))
    assert p.lines[0] == "line 4"


def test_mouse_mode_is_undone_and_optional(doc):
    p = doc()
    assert b"\x1b[?1002h" in p.raw
    p.press("q")
    assert p.finish() == 0 and p.raw.rindex(b"\x1b[?1002l") > p.raw.rindex(b"\x1b[?1002h")
    q = doc("--set", "mouse.enabled=false")
    assert b"\x1b[?1002h" not in q.raw and "copy" not in q.text


def test_no_button_in_what_is_printed(doc):
    p = doc("-F", rows=40)
    assert p.finish() == 0 and "copy" not in p.text and "return 2" in p.text


def test_table_buttons(pager, tmp_path):
    table = "| a | b |\n|---+---|\n| 1 | x, y |\n#+TBLFM: $1=1"
    (tmp_path / "a.org").write_text(f"before\n\n{table}\n\nafter\n")
    p = pager("--no-color", "a.org", rows=20).wait("after")
    p.mouse(("M", 0, *p.cell("csv"))).wait("Copied 2 lines")
    assert p.copied["c"] == p.copied["p"] == 'a,b\n1,"x, y"'
    x, y = p.cell("x, y")
    assert p.screen.buffer[y][x].reverse
    p.mouse(("M", 0, *p.cell("src"))).wait("Copied 4 lines")
    assert p.copied["c"] == table


def test_note_button(pager, tmp_path):
    (tmp_path / "a.md").write_text("> [!note]\n> - first\n>\n>   second\n\nafter\n")
    p = pager("a.md").wait("after")
    p.mouse(("M", 0, *p.cell("copy"))).wait("Copied")
    assert p.copied["c"] == "\u2022 first\n\n  second"


def test_footnote_links(pager, tmp_path):
    filler = "\n\n".join(f"para {i}" for i in range(30))
    (tmp_path / "a.md").write_text(f"one[^x]\n\n{filler}\n\ntwo[^x]\n\n{filler}\n\n[^x]: The note.\n")
    p = pager("--no-color", "a.md").wait("one[x]")

    def click(text):
        x, y = p.cell(text)
        p.mouse(("M", 0, x, y), ("m", 0, x, y))

    click("[x]")
    p.wait("The note. \u21a91 \u21a92")
    x, y = p.cell("[x]")
    assert p.screen.buffer[y][x].reverse and not p.copied
    click("\u21a92")
    p.wait("two[x]")
    click("[x]")
    p.wait("The note.")
    click("\u21a91")
    p.wait("one[x]")
    # The place left behind is marked, as after a search.
    p.press("'", "'").wait("The note.")
    assert b"]8;;#" not in p.raw


@pytest.mark.parametrize("suffix, mime", [("png", "image/png"), ("jpg", "image/jpeg"), ("gif", "image/gif")])
def test_image_button_copies_the_file(pager, tmp_path, suffix, mime):
    # Noise makes a file that takes many packets.
    Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3)).save(tmp_path / f"i.{suffix}")
    (tmp_path / "a.md").write_text(f"![i](i.{suffix})\n\nend\n")
    p = pager("a.md", graphics=True, rows=30).wait(f"\u29c9 {suffix}")
    p.mouse(("M", 0, *p.cell(f"\u29c9 {suffix}"))).wait(f"Copied {mime}")
    data = (tmp_path / f"i.{suffix}").read_bytes()
    assert p.data == {"p": (mime, data), "c": (mime, data)}
    # An image file that is viewed itself fits the screen along with its button.
    q = pager(f"i.{suffix}", graphics=True, rows=30).wait(f"\u29c9 {suffix}")
    assert "ALL" in q.status


def test_refused_copy_is_reported(pager, tmp_path):
    Image.new("RGB", (9, 9)).save(tmp_path / "i.png")
    p = pager("i.png", graphics=True).wait("\u29c9 png")
    p.copy_status = b"EPERM"
    p.mouse(("M", 0, *p.cell("\u29c9 png"))).wait("not allowed")


@pytest.mark.parametrize(
    "lang, program, text",
    [
        ("dot", "dot", "graph { a -- b }"),
        ("mermaid", "mmdr", "flowchart LR\n  a --> b"),
        ("plantuml", "plantuml", "A -> B: hi"),
        ("math", "pdflatex", "x^2"),
    ],
)
def test_diagram_buttons(pager, tmp_path, lang, program, text):
    if not shutil.which(program) or not shutil.which("rsvg-convert"):
        pytest.skip(f"needs {program} and rsvg-convert")
    (tmp_path / "a.md").write_text(f"```{lang}\n{text}\n```\n\nend\n")
    name = "latex" if lang == "math" else lang
    names = [name, "png", "svg"] if lang == "math" else [name, "org", "png", "svg"]
    p = pager("a.md", graphics=True, rows=40).wait(" ".join(f"\u29c9 {n}" for n in names), 30)
    p.mouse(("M", 0, *p.cell(f"\u29c9 {name}"))).wait("Copied")
    assert p.copied["c"] == text and not p.data
    if lang != "math":
        p.mouse(("M", 0, *p.cell("\u29c9 org"))).wait("Copied")
        assert p.copied["c"] == f"#+begin_src {lang}\n{text}\n#+end_src"
    p.mouse(("M", 0, *p.cell("\u29c9 svg"))).wait("Copied image/svg", 30)
    mime, data = p.data["c"]
    assert mime == "image/svg+xml" and b"<svg" in data
    p.mouse(("M", 0, *p.cell("\u29c9 png"))).wait("Copied image/png", 30)
    im = Image.open(io.BytesIO(p.data["p"][1]))
    # Dark on white, whatever the terminal's colors are.
    assert im.format == "PNG" and im.mode == "RGB" and im.getpixel((0, 0)) == (255, 255, 255)
    assert im.convert("L").getextrema()[0] < 130


def test_no_image_buttons_without_terminal_support(ctx, tmp_path):
    from pager.layout import layout
    from pager.parse import markdown

    Image.new("RGB", (9, 9)).save(tmp_path / "i.png")
    ctx.mouse = ctx.caps.graphics = True
    assert not any(x.buttons for x in layout(markdown.parse("![i](i.png)\n", tmp_path), ctx).lines)
    ctx.caps.clipboard = True
    assert any(x.buttons for x in layout(markdown.parse("![i](i.png)\n", tmp_path), ctx).lines)
