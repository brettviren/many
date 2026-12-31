import json
import shutil
import subprocess

import pytest

from many.doc import Code, Heading, Image, Lines, List, Para, Quote, Rule, Run, Table, plain
from many.parse import markdown, org, pandoc


def kinds(document):
    return [type(b).__name__ for b in document.blocks]


def role_of(document, text):
    for block in document.blocks:
        for run in getattr(block, "runs", None) or ():
            if run.text == text:
                return run.roles
    raise AssertionError(f"no run {text!r}")


def test_markdown_blocks():
    d = markdown.parse('# T\n\ntext\n\n> q\n\n---\n\n```py title="x"\na\n```\n\n| a |\n|--:|\n| 1 |\n')
    assert kinds(d) == ["Heading", "Para", "Quote", "Rule", "Code", "Table"]
    assert d.title == "T"
    code = d.blocks[4]
    assert (code.lang, code.text, code.caption) == ("py", "a", "x")
    assert d.blocks[5].aligns == ["right"]


def test_markdown_inline():
    d = markdown.parse("**b** *i* `c` ~~s~~ $x^2$ <kbd>k</kbd> H<sub>2</sub>O [l](u) http://a.b/c\n")
    for text, role in (
        ("b", "bold"),
        ("i", "italic"),
        ("c", "code"),
        ("s", "strike"),
        ("x^2", "math"),
        ("k", "kbd"),
        ("2", "sub"),
        ("l", "link"),
        ("http://a.b/c", "link"),
    ):
        assert role in role_of(d, text)


def test_markdown_lists_and_alerts():
    d = markdown.parse("- [x] a\n- [ ] b\n  1. c\n\n> [!NOTE]\n> hey\n")
    items = d.blocks[0].items
    assert [i.check for i in items] == ["done", "todo"]
    assert isinstance(items[1].blocks[1], List) and items[1].blocks[1].start == 1
    assert d.blocks[1].kind == "note" and plain(d.blocks[1].blocks[0].runs) == "hey"


def test_markdown_images(tmp_path):
    d = markdown.parse("![a](x.png)\n\n![b](https://e.com/y.png)\n\n<p><img src='z.png' alt='c'></p>\n", str(tmp_path))
    assert d.blocks[0].path == str(tmp_path / "x.png")
    # Remote images are links, never fetched.
    assert isinstance(d.blocks[1], Para) and d.blocks[1].runs[0].href == "https://e.com/y.png"
    assert isinstance(d.blocks[2], Image) and d.blocks[2].alt == "c"


def test_markdown_front_matter_and_footnotes():
    d = markdown.parse("---\ntitle: X\nkey: 1\n---\n\na[^1]\n\n[^1]: note\n")
    assert d.title == "X" and isinstance(d.blocks[0], Heading) and d.blocks[0].level == 0
    assert d.blocks[1].text == "key: 1"
    assert isinstance(d.blocks[-1], List) and isinstance(d.blocks[-2], Rule)


ORG = """#+title: T
#+author: A
* TODO [#A] Head /it/ :x:y:
SCHEDULED: <2026-01-02 Fri>
:PROPERTIES:
:ID: 1
:END:
Para *b* and =v= [[https://a.b][desc]] with a_{1} x^2 \\alpha.
# comment

- a
  more
  - nested
- [X] b


1. one
2. two


- term :: meaning

| h | n |
|---+---|
| x | 1 |

#+caption: cap
#+BEGIN_SRC python :results x
,* star
def f(): pass
#+END_SRC
: fixed
#+begin_warning
Hot
#+end_warning
#+begin_verse
one
  two
#+end_verse
-----
\\[ x \\]
"""


def test_org_blocks():
    d = org.parse(ORG)
    assert d.title == "T"
    assert kinds(d) == [
        "Heading",
        "Para",
        "Heading",
        "Para",
        "Para",
        "List",
        "List",
        "List",
        "Table",
        "Code",
        "Code",
        "Quote",
        "Lines",
        "Rule",
        "Code",
    ]
    head = d.blocks[2]
    assert [r.roles for r in head.runs if r.text in ("TODO", "[A]", "it")] == [("todo",), ("priority",), ("italic",)]
    assert plain(head.extra) == "x y"
    bullets, numbers, terms, table, src, fixed, warning, verse, _, math = d.blocks[5:]
    assert plain(bullets.items[0].blocks[0].runs) == "a more"
    assert plain(bullets.items[0].blocks[1].items[0].blocks[0].runs) == "nested"
    assert bullets.items[1].check == "done"
    assert numbers.start == 1 and len(numbers.items) == 2
    assert plain(terms.items[0].term) == "term"
    assert len(table.head) == 1 and table.aligns == [None, "right"]
    assert src.text.startswith("* star") and src.lang == "python" and src.caption == "cap"
    assert fixed.text == "fixed"
    assert isinstance(warning, Quote) and warning.kind == "warning"
    assert isinstance(verse, Lines)
    assert isinstance(math, Code) and math.lang == "math" and math.text.strip() == "x"


def test_org_inline():
    d = org.parse(ORG)
    para = d.blocks[4]
    found = {r.text: r.roles for r in para.runs}
    assert found["b"] == ("bold",) and found["v"] == ("code",) and found["desc"] == ("link",)
    assert found["1"] == ("sub",) and found["2"] == ("sup",)
    assert "α" in plain(para.runs)


def test_org_markup_needs_boundaries():
    d = org.parse("a/b/c 2*3*4 snake_case_name /usr/bin/x and ~a~b\n")
    assert plain(d.blocks[0].runs) == "a/b/c 2*3*4 snake_case_name /usr/bin/x and ~a~b"


@pytest.mark.parametrize("text", ["", "*", "* ", "#+begin_src\nx", "- ", "|", ":x:", "[fn:1]", "\\begin{a}", "\\["])
def test_org_survives_fragments(text):
    org.parse(text)


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
def test_pandoc():
    text = "# T\n\nA *b* [l](u).\n\n- x\n- y\n\n| a | b |\n|---|--:|\n| 1 | 2 |\n\n```c\nint x;\n```\n"
    tree = json.loads(subprocess.run(["pandoc", "-t", "json"], input=text, capture_output=True, text=True).stdout)
    d = pandoc.parse(tree)
    assert kinds(d) == ["Heading", "Para", "List", "Table", "Code"]
    table = next(b for b in d.blocks if isinstance(b, Table))
    assert table.aligns == [None, "right"] and plain(table.rows[0][1]) == "2"


def test_remote_image_urls():
    from many.remote import document_urls, suffix_of

    assert suffix_of("https://a.b/c.PNG?x=1#y") == ".png"
    assert suffix_of("https://a.b/c.png/view") is None and suffix_of("https://img.png") is None
    text = "# ![h](http://a/h.svg)\n\n[![x](http://a/x.png)](http://a/)\n\n- [l](http://a/l.gif)\n\n| t |\n|---|\n| ![t](http://a/t.jpg) |\n\n![n](http://a/none) ![local](l.png)\n"
    want = [f"http://a/{n}" for n in ("h.svg", "x.png", "l.gif", "t.jpg")]
    assert document_urls(markdown.parse(text).blocks) == want
    assert document_urls(org.parse("- [[http://a/o.png]]\n").blocks) == ["http://a/o.png"]


def tables(blocks):
    for block in blocks:
        if isinstance(block, Table):
            yield block
        yield from tables(getattr(block, "blocks", None) or [])
        for item in getattr(block, "items", None) or []:
            yield from tables(item.blocks)


def test_org_table_source():
    table = """\
#+name: costs
#+caption: Some costs
#+attr_latex: :environment longtable
| <l>  | <r5> |
| Item | Cost |
|------+------|
| one  |    1 |
| sum  |    1 |
#+TBLFM: @>$2=vsum(@I..@-1)
#+TBLFM: $3=$2"""
    text = f"#+title: T\n{table}\n\nafter\n\n#+name: other\n\n| x |\n"
    first, second = tables(org.parse(text).blocks)
    assert first.source == table and second.source == "| x |"
    assert first.csv() == "Item,Cost\none,1\nsum,1"
    listed = "- item\n" + "\n".join("  " + x for x in table.split("\n")) + "\n- | y |\n"
    first, second = tables(org.parse(listed).blocks)
    assert first.source == table and second.source == "| y |"


def test_markdown_table_source():
    table = "| a | b |\n|:--|--:|\n| **x** | `y` |"
    text = f"---\nk: v\n---\n\n{table}\n\n" + "".join(f"> {x}\n" for x in table.split("\n"))
    text += "\n- | a | b |\n  |:--|--:|\n  | **x** | `y` |\n"
    found = list(tables(markdown.parse(text).blocks))
    assert [t.source for t in found] == [table] * 3
    assert found[0].csv() == "a,b\nx,y"


def test_csv_quotes_and_fills():
    table = Table([], [[[Run('a "b"')], [Run("c\nd")]], [[Run("e")]]])
    assert table.csv() == '"a ""b""","c\nd"\ne,'


@pytest.mark.parametrize(
    "parse, text",
    [
        (markdown.parse, "a[^n] and\n\n| b[^n] |\n|---|\n\n[^n]: note\n"),
        (org.parse, "a[fn:n] and\n\n| b[fn:n] |\n\n[fn:n] note\n"),
    ],
)
def test_footnotes_link_both_ways(parse, text):
    blocks = parse(text).blocks
    mark = [r for r in blocks[0].runs if r.roles == ("footnote",)]
    cell = [r for r in (blocks[1].head or blocks[1].rows)[0][0] if r.roles == ("footnote",)]
    assert [r.href for r in mark + cell] == ["#fn>[n]>1", "#fn>[n]>2"]
    note = blocks[-1].items[0]
    assert note.refs == ["#fnref>[n]>1", "#fnref>[n]>2"] and note.term[0].href == note.refs[0]


def test_inline_and_missing_footnotes_have_no_links():
    blocks = org.parse("a[fn:: inline] b[fn:gone]\n\n[fn:1] other\n").blocks
    assert not any(r.href for r in blocks[0].runs) and blocks[1].items[0].refs is None


def test_org_attachments(tmp_path):
    ident = "83094a25-877e-4ce0"
    for path in (f"data/83/{ident[2:]}/a.png", "own/b.svg", f"att/83094a/{ident[6:]}/c.jpg", "data/__/x/x/d.png"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")
    text = f"""\
#+title: T
:PROPERTIES:
:ID: x
:END:
[[attachment:d.png]]
* One
SCHEDULED: <2026-12-31 Thu>
:PROPERTIES:
:ID:       {ident}
:END:
[[attachment:a.png]]

[[attachment:a.png][a.png]]

[[attachment:a.png][a description]] and [[attachment:notes.txt]]

[[attachment:gone.png]]
** Two
:PROPERTIES:
:DIR: own
:END:
[[attachment:b.svg]]

[[attachment:c.jpg]]
* Three
[[attachment:a.png]]
"""
    blocks = org.parse(text, str(tmp_path), attach_dir=str(tmp_path / "att")).blocks
    found = [b.path.removeprefix(f"{tmp_path}/") for b in blocks if isinstance(b, Image)]
    a = f"data/83/{ident[2:]}/a.png"
    assert found[:3] == ["data/__/x/x/d.png", a, a] and found[3].endswith("gone.png")
    assert found[4:6] == ["own/b.svg", f"att/83094a/{ident[6:]}/c.jpg"]
    links = [r for b in blocks if isinstance(b, Para) for r in b.runs if r.href]
    assert [r.text for r in links] == ["a description", "attachment:notes.txt"] and not any(r.image for r in links)
    # The last entry has only the ID of the file, whose folder lacks this image.
    assert found[6].endswith("__/x/x/a.png")
    assert org.parse("[[attachment:a.png]]\n").blocks[0].runs[0].text == "attachment:a.png"


def test_org_source_of_diagrams():
    block = "#+name: fig\n#+begin_src dot :file fig.svg\n  graph { a }\n#+end_src"
    assert org.parse(f"text\n\n{block}\n").blocks[1].source == block
    text = "@startmindmap\n* a\n** b\n#+x\n,* c\n@endmindmap"
    made = org.source_block(text, "plantuml")
    assert "\n,* a\n,** b\n,#+x\n,,* c\n" in made
    assert org.parse(made).blocks[0].text == text


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
def test_html_tables_for_layout_and_data(ctx):
    from many.layout import layout

    def comment(width, text):
        return (
            f"<tr><td><table><tr><td><img src='s.gif' height='1' width='{width}'></td><td><a href='v'></a></td>"
            f"<td><div>by {text}</div><br><div>{text} one<p>two</p><pre><code>x = 1</code></pre></div></td></tr></table></td></tr>"
        )

    data = "<table><tr><th>k</th><th>v</th></tr><tr><td>a</td><td><ul><li>p</li><li>q</li></ul></td></tr></table>"
    grid = "<table><tr><td>1</td><td>2</td></tr><tr><td>3</td><td>4</td></tr></table>"
    title = "<table><tr><td><span></span></td><td>title</td></tr><tr><td></td><td>points</td></tr></table>"
    text = f"<table><tr><td>{title}<table>{comment(0, 'ann')}{comment(40, 'bob')}</table>{grid}<br>end<br><br></td></tr></table>{data}{grid}"
    out = subprocess.run(["pandoc", "-f", "html", "-t", "json"], input=text.encode(), capture_output=True, check=True)
    d = pandoc.parse(json.loads(out.stdout))
    assert kinds(d) == ["Para"] * 5 + ["Code", "Quote", "Table", "Para", "Table", "Table"]
    assert [plain(b.runs) for b in d.blocks[:5]] == ["title", "points", "by ann", "ann one", "two"]
    assert plain(d.blocks[8].runs) == "end"
    reply = d.blocks[6]
    assert (reply.kind, reply.indent) == ("plain", 4) and kinds(reply) == ["Para"] * 3 + ["Code"]
    assert plain(d.blocks[9].rows[0][1]) == "• p\n• q"
    lines = [line.prefix + line.spans for line in layout(d, ctx).lines]
    assert "      bob one" in ["".join(s.text for s in line) for line in lines]
