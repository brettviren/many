import pytest

from pager.images import smart_size, svg_size
from pager.layout import _share, layout, math_text
from pager.parse import markdown, org
from pager.term import cells


def view(ctx, text, parse=markdown.parse, **kw):
    return layout(parse(text), ctx, **kw)


def full(v):
    return ["".join(s.text for s in (*x.prefix, *x.spans)) for x in v.lines]


@pytest.mark.parametrize("cols", [12, 20, 33, 60, 140])
@pytest.mark.parametrize("sized", [False, True])
def test_nothing_is_wider_than_the_screen(ctx, cols, sized):
    ctx.cols = cols
    ctx.caps.text_size = sized
    text = "# A long heading with Internationalization\n\npara with averyveryveryverylongwordindeed and 日本語のテキスト\n\n"
    text += "- item one two three\n  1. nested item text\n\n> quote quote quote\n\n```\ncode code code code code code\n```\n"
    text += "\n| a b c d | e f g |\n|---|---|\n| long cell contents here | x |\n\nH<sub>2</sub>O\n"
    for line in view(ctx, text).lines:
        assert cells(line.prefix) + cells(line.spans, line.scale) <= max(cols, 12), full(view(ctx, text))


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
    monkeypatch.setattr("pager.layout.probe", lambda p: (100, 50, "svg"))
    monkeypatch.setattr("pager.layout._mtime", lambda p: 0)
    assert [bool(x.image) for x in view(ctx, text).lines] == [True]
    assert not any(x.image for x in view(ctx, text, diagram_mode="code").lines)
    both = view(ctx, text, diagram_mode="both").lines
    assert both[0].image and any("graph" in x.text for x in both)
    assert not any(x.image for x in view(ctx, text, modes={1: "code"}).lines)
    job.path, job.error = None, "broke"
    assert "⚠ broke" in "\n".join(full(view(ctx, text)))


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
