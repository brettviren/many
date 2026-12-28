import pytest

from pager.lines import Line, Span
from pager.search import Search
from pager.style import PLAIN
from pager.view import DocView


def doc(*lines):
    return DocView([Line([Span(t, PLAIN)], cont=c) for t, c in lines])


@pytest.mark.parametrize(
    "typed,text,found",
    [
        ("cfgld", "call config_load now", "config_load"),
        ("config", "my config here", "config"),
        ("onfig", "my config here", "onfig"),
        ("gvn", "getValueNow", "getValueN"),
        ("vn", "getValueNow", "ValueN"),
        ("two words", "it has two  more words", "two  more words"),
        ("cfgld", "c f g l d", None),
        ("abc", "a very long beginning c", None),
    ],
)
def test_fuzzy(typed, text, found):
    spans = Search(typed, fuzzy=True).spans(text)
    assert (text[slice(*spans[0])] if spans else None) == found


def test_case():
    assert Search("abc").spans("ABC") and not Search("Abc").spans("abc")
    assert not Search("abc", "sensitive").spans("ABC")
    assert Search("Abc", "ignore").spans("abc")


def test_bad_pattern_is_literal():
    s = Search("a(b")
    assert s.error and s.spans("xa(b") == [(1, 4)]


def test_matches_cross_filled_lines():
    v = doc(("one two", None), ("three four", " "), ("other", None))
    match = Search("two three").find(v, 0, -1, 1)
    assert match == [(0, 4, 7), (1, 0, 5)]
    assert Search("two three").on_line(v, 1) == [match]


def test_find_steps_both_ways():
    v = doc(("x a x", None), ("b", None), ("x", None))
    s = Search("x")
    seen, at = [], (0, -1)
    while m := s.find(v, *at, 1):
        at = m[0][:2]
        seen.append(at)
    assert seen == [(0, 0), (0, 4), (2, 0)]
    back = []
    while m := s.find(v, *at, -1):
        at = m[0][:2]
        back.append(at)
    assert back == [(0, 4), (0, 0)]
