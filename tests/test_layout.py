import pytest

from many.images import smart_size, svg_size
from many.layout import COPY_BUTTON, _share, layout, math_text
from many.lines import Span, cut_rows, fill_end, parse_scale
from many.parse import markdown, org
from many.style import PLAIN
from many.term import cells, character_at


def view(ctx, text, parse=markdown.parse, **kw):
    return layout(parse(text), ctx, **kw)


def full(v):
    return ["".join(s.text for s in (*x.prefix, *x.spans, *x.suffix)) for x in v.lines]


@pytest.mark.parametrize("cols", [12, 20, 33, 60, 140])
@pytest.mark.parametrize("sized", [False, True])
def test_nothing_is_wider_than_the_screen(ctx, cols, sized):
    ctx.cols = cols
    ctx.mouse = sized
    ctx.caps.text_size = sized
    text = "# A long heading with Internationalization\n\npara with averyveryveryverylongwordindeed and 日本語のテキスト\n\n"
    text += "- item one two three\n  1. nested item text\n\n> quote quote quote\n\n```\ncode code code code code code\n```\n"
    if ctx.mouse:
        text += "\n```averylonglanguage\ncode\n```\n"
    text += "\n| a b c d | e f g |\n|---|---|\n| long cell contents here | x |\n\nH<sub>2</sub>O\n"
    for line in view(ctx, text).lines:
        assert cells(line.prefix) + cells(line.spans, line.scale) + cells(line.suffix) <= max(cols, 12), full(
            view(ctx, text)
        )


def test_paragraph_lines_continue(ctx):
    v = view(ctx, "word " * 40)
    assert [x.cont for x in v.lines][:2] == [None, " "]
    assert " ".join(x.text for x in v.lines) == ("word " * 40).strip()


def test_headings_scale_only_with_support(ctx):
    assert all(x.scale is None for x in view(ctx, "# T\n").lines)
    ctx.caps.text_size = True
    v = view(ctx, "# T\n\nx\n")
    assert v.lines[0].scale and v.lines[0].height == 2
    assert v.headings == [(0, 1, "T")]


def test_diagram_modes(ctx, monkeypatch):
    text = "```dot\ngraph{a}\n```\n"
    assert any("graph" in x for x in full(view(ctx, text)))
    ctx.caps.graphics = True
    job = type("Job", (), {"path": "d.svg", "error": None})()
    monkeypatch.setattr(ctx, "diagram", lambda *a: job)
    monkeypatch.setattr("many.layout.probe", lambda p: (100, 50, "svg"))
    monkeypatch.setattr("many.layout._mtime", lambda p: 0)
    assert [bool(x.image) for x in view(ctx, text).lines] == [True]
    assert not any(x.image for x in view(ctx, text, diagram_mode="code").lines)
    both = view(ctx, text, diagram_mode="both").lines
    assert both[0].image and any("graph" in x.text for x in both)
    assert not any(x.image for x in view(ctx, text, modes={1: "code"}).lines)
    job.path, job.error = None, "broke"
    assert "⚠ broke" in "\n".join(full(view(ctx, text)))


def test_code_has_a_button_only_with_a_mouse(ctx):
    text = "```python\nx\n```\n\n```\ny\n```\n"
    assert not any(COPY_BUTTON in x for x in full(view(ctx, text)))
    ctx.mouse = True
    assert sum(COPY_BUTTON in x for x in full(view(ctx, text))) == 2


def test_code_background_is_a_rectangle(ctx):
    ctx.mouse = True
    for text in ("```py\nx\n```\n", "> ```\n> x\n> ```\n", "- ```\n  x\n  ```\n"):
        lines = [x for x in view(ctx, text).lines if x.code]
        assert {fill_end(x) for x in lines} == {cells([*lines[0].prefix, *lines[0].suffix])} == {ctx.cols - 2}


def test_source_of_code(ctx):
    ctx.cols = 24
    code = "if x:\n\ttab = 'a long line that wraps'  \n\n\tend"
    v = view(ctx, f"text\n\n```\n{code}\n```\n")
    region = v.region(next(i for i, x in enumerate(v.lines) if x.code))
    last = region[-1]
    assert any(v.line(i).cont == "" for i in region)
    assert v.selected_text((region[0], 0), (last, len(v.line(last).text)), False) == code
    assert v.region(0) is None


def whole(v, i):
    region = v.region(i)
    return v.selected_text((region[0], v.first(region[0], False)), (region[-1], len(v.line(region[-1]).text)), False)


def test_text_of_a_section(ctx):
    ctx.cols, ctx.mouse = 30, True
    long = "one two three four five six seven eight nine ten"
    text = f"out\n\n> [!note]\n> {long}\n>\n> - a\n>\n>   b\n>\n> ```sh\n> \tx  \n> y\n> ```\n>\n> > inner\n\nout\n"
    v = view(ctx, text)
    lines = full(v)
    at = {word: next(i for i, x in enumerate(lines) if word in x) for word in ("one", "inner", "out")}
    assert whole(v, at["one"]) == f"Note\n{long}\n\n• a\n\n  b\n\n\tx  \ny\n\ninner"
    assert whole(v, at["inner"]) == "inner"
    assert v.region(at["out"]) is None


def test_buttons_of_quotes(ctx):
    text = "> plain\n\n> [!tip]\n> body\n>\n> > inner\n"
    assert not any(x.suffix for x in view(ctx, text).lines)
    ctx.mouse = True
    v = view(ctx, text)
    got = []
    for i, line in enumerate(v.lines):
        for button in line.buttons.values():
            region = v.button_region(i, button)
            last = region[-1]
            got.append(v.selected_text((region[0], 0), (last, len(v.line(last).text)), False))
    assert got == ["plain", "body\n\ninner", "inner"]
    assert next(x for x in full(v) if "Tip" in x).endswith("⧉ copy")


def test_buttons_of_tables(ctx):
    ctx.mouse = True
    text = '| a | b |\n|---|---|\n| x, y | say "hi" |\n| *z* | |\n'
    found = [x.buttons for x in view(ctx, text).lines if x.buttons]
    assert len(found) == 1 and list(found[0]) == ["⧉ csv", "⧉ src"]
    assert found[0]["⧉ csv"].text == 'a,b\n"x, y","say ""hi"""\nz,'
    assert found[0]["⧉ src"].text == text.strip()
    ctx.cols = 12
    assert [list(x.buttons) for x in view(ctx, "|a|\n|-|\n|b|\n").lines if x.buttons] == [["csv", "src"]]


def test_text_of_verse(ctx):
    v = view(ctx, "#+begin_verse\na\n   b\n#+end_verse\n\n#+begin_center\nmid\n#+end_center\n", org.parse)
    assert whole(v, 0) == "a\n   b"
    assert whole(v, len(v) - 1) == "mid"


def test_character_at():
    spans = [Span("ab日c", PLAIN)]
    assert [character_at(spans, n) for n in range(7)] == [(0, 1), (1, 2), (2, 3), (2, 3), (3, 4), (4, 4), (4, 4)]
    scale = parse_scale(2)
    assert [character_at([Span("ab", PLAIN)], n, scale) for n in range(5)] == [(0, 1), (0, 1), (1, 2), (1, 2), (2, 2)]
    small = [Span("abcd", PLAIN._replace(shift=1)), Span("e", PLAIN)]
    assert [character_at(small, n)[0] for n in range(4)] == [0, 2, 4, 5]


def test_cut_rows_with_tabs():
    # "a\tb" is shown as a, seven spaces and b.
    assert cut_rows(["a\tb"], 0, 9) == "a\tb"
    assert cut_rows(["a\tb"], 1, 8) == "\t"
    assert cut_rows(["a\tb"], 4, 5) == "\t"
    assert cut_rows(["a\tb"], 8, 9) == "b"
    assert cut_rows(["a\tb"], 0, 1) == "a"
    assert cut_rows(["日\tb", "c"], 0, 1) == "日\tb\nc"
    assert cut_rows(["日\tb"], 7, 8) == "b"
    assert cut_rows(["ab"], 2, 2) == ""


def test_missing_image_is_described(ctx):
    ctx.caps.graphics = True
    assert "No such file" in "\n".join(full(view(ctx, "![alt](nope.png)\n")))


def test_org_layout(ctx):
    text = "\n".join(full(view(ctx, "* H :t:\n- [ ] a\n- b :: c\n", org.parse)))
    assert "H  t" in text and "☐ a" in text and "b" in text


def test_smart_size():
    cell = (10, 20)
    # Large images shrink, keeping their shape.
    cols, rows = smart_size(4000, 2000, cell, 80, 20, screen=(800, 480))
    assert cols <= 80 and rows <= 20 and abs(cols * 10 / (rows * 20) - 2) < 0.2
    # A tiny icon grows, but only moderately.
    cols, rows = smart_size(16, 16, cell, 80, 20, screen=(800, 480))
    assert 3 <= cols <= 5 and rows <= 4
    # Medium images keep their natural size.
    assert smart_size(400, 200, cell, 80, 20, screen=(800, 480)) == (40, 10)


def test_svg_size():
    assert svg_size(b'<svg width="72pt" height="36pt" viewBox="0 0 1 1">') == (96, 48)
    assert svg_size(b'<svg viewBox="0 0 30 40">') == (30, 40)
    assert svg_size(b'<svg width="100%" viewBox="0 0 30 40">') == (30, 40)


def test_share_fits():
    for natural, smallest, room in (
        ([50, 5, 80], [10, 5, 9], 60),
        ([9, 9], [9, 9], 5),
        ([1], [1], 0),
        ([30, 31], [30, 31], 40),
    ):
        assert sum(_share(natural, smallest, room)) <= max(room, len(natural))


def test_math_text():
    assert math_text(r"\alpha_i \le \beta^2") == "αᵢ ≤ β²"


def test_table_column_of_blank_cells(ctx):
    from many.doc import Document, Run, Table

    table = Table([], [[[Run("a")], [Run("\n")]], [[Run("b")], []]], [None, None])
    assert layout(Document([table]), ctx)


def test_no_break_space_before_a_link(ctx):
    from many.doc import Document, Para, Run

    runs = [Run("a "), Run("\xa0"), Run("help", ("link",), "x"), Run(" b")]
    assert "".join(s.text for s in layout(Document([Para(runs)]), ctx).line(0).spans) == "a \xa0help b"
