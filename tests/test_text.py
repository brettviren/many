import pytest

from pager import ansi
from pager.lines import Scale, Span, expand_tabs, highlight_spans, parse_scale, scaled_chunks, split_rows
from pager.style import BOLD, PLAIN, UNDERLINE, parse_style, sgr
from pager.width import clean, clusters, cut, text_width


@pytest.mark.parametrize(
    "text,width",
    [("abc", 3), ("日本", 4), ("e\u0301", 1), ("👩\u200d👩\u200d👧", 2), ("🇺🇸", 2), ("❤\ufe0f", 2), ("👍🏽", 2)],
)
def test_width(text, width):
    assert text_width(text) == width


def test_cut_does_not_split_wide_characters():
    assert cut("日本語", 3) == ("日", "本語")
    assert cut("hello", 2) == ("he", "llo")
    assert [c for c, _ in clusters("ae\u0301b")] == ["a", "e\u0301", "b"]


def test_clean_shows_controls():
    assert clean("a\x1b[2Jb\x07") == "a^[[2Jb^G"
    assert clean("x\u202ey") == "x<U+202E>y"
    assert clean("tab\there\n") == "tab\there\n"


def test_style_parsing():
    s = parse_style("bold red on #123")
    assert s.attrs == BOLD and s.fg == 1 and s.bg == "#112233"
    assert sgr(s, "none") == "\x1b[1m"
    with pytest.raises(ValueError):
        parse_style("bold nonsense")


def test_ansi_colors_and_overstrike():
    spans, style = ansi.parse_line("\x1b[1;31mred\x1b[0m plain")
    assert [s.text for s in spans] == ["red", " plain"]
    assert spans[0].style.fg == 1 and style == PLAIN
    spans, _ = ansi.parse_line("N\x08NA\x08A _\x08u")
    assert spans[0].text == "NA" and spans[0].style.attrs == BOLD
    assert spans[-1].text == "u" and spans[-1].style.attrs == UNDERLINE
    spans, _ = ansi.parse_line("\x1b[38;2;1;2;3ma\x1b[38;5;200mb\x1b[4:3mc")
    assert spans[0].style.fg == "#010203" and spans[1].style.fg == 200


def test_ansi_drops_other_sequences():
    assert ansi.strip("a\x1b[2Jb\x1b]0;title\x07c\x1b_Gi=1;x\x1b\\d") == "abcd"  # noqa: B005


def test_split_and_tabs():
    rows = split_rows([Span("abcdef", PLAIN), Span("gh", PLAIN)], 5)
    assert ["".join(s.text for s in r) for r in rows] == ["abcde", "fgh"]
    assert expand_tabs([Span("a\tb", PLAIN)], 4)[0].text == "a   b"
    assert split_rows([], 5) == [[]]


def test_highlight_spans():
    mark = parse_style("reverse")
    out = highlight_spans([Span("abc", PLAIN), Span("def", PLAIN)], [(2, 4, mark)])
    assert [(s.text, s.style == mark) for s in out] == [("ab", False), ("c", True), ("d", True), ("ef", False)]


def test_scales():
    assert parse_scale(1) is None
    assert parse_scale(2) == Scale(2, 1, 1)
    assert parse_scale(1.5) == Scale(2, 3, 4)


@pytest.mark.parametrize("text", ["Write a parser", "Internationalization", "日本語の見出し", "x"])
def test_scaled_chunks_keep_text_and_limits(text):
    for factor in (1.25, 1.5, 1.75, 2.5):
        scale = parse_scale(factor)
        chunks = scaled_chunks(text, scale)
        assert "".join(c[0] for c in chunks) == text
        assert all(1 <= c[1] <= 7 for c in chunks)
