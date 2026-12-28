"""A small reader for the fragments of HTML found in markdown files.

Whole HTML documents go through pandoc instead.
"""

import re
from html.parser import HTMLParser

from ..doc import Code, Heading, Image, Item, List, Para, Rule, Run

_MARKS = {
    "b": "bold", "strong": "bold", "summary": "bold", "i": "italic", "em": "italic", "u": "underline",
    "s": "strike", "del": "strike", "sub": "sub", "sup": "sup", "kbd": "kbd", "code": "code", "tt": "code",
}  # fmt: skip
_BREAKS = {
    "p",
    "div",
    "details",
    "summary",
    "center",
    "section",
    "table",
    "tr",
    "dl",
    "dt",
    "dd",
    "figure",
    "figcaption",
}


class _Fragment(HTMLParser):
    def __init__(self, reader):
        super().__init__(convert_charrefs=True)
        self.reader = reader
        self.out = []
        self.runs = []
        self.roles = []
        self.hrefs = []
        self.level = None
        self.pre = None
        self.skip = 0
        self.lists = []

    def flush(self):
        runs, self.runs = self.runs, []
        images = [r for r in runs if r.image]
        if not any(r.text.strip() for r in runs) and not images:
            return
        while runs and not runs[0].text.strip() and not runs[0].image:
            runs = runs[1:]
        if self.level:
            made = [Heading(self.level, runs)]
        elif images and not any(r.text.strip() for r in runs if not r.image):
            made = [Image(r.image, alt=r.text) for r in images]
        else:
            made = [Para(runs)]
        if self.lists and self.lists[-1].items:
            self.lists[-1].items[-1].blocks += made
        else:
            self.out += made

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "br":
            self.runs.append(Run("\n", tuple(self.roles)))
        elif tag == "hr":
            self.flush()
            self.out.append(Rule())
        elif tag == "img":
            href = self.hrefs[-1] if self.hrefs else None
            self.runs.append(self.reader.image(attrs.get("src") or "", attrs.get("alt") or "", tuple(self.roles), href))
        elif tag == "a":
            self.hrefs.append(attrs.get("href"))
            if attrs.get("href"):
                self.roles.append("link")
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = int(tag[1])
        elif tag == "pre":
            self.flush()
            self.pre = ""
        elif tag in ("ul", "ol"):
            self.flush()
            self.lists.append(List([], 1 if tag == "ol" else None, True))
        elif tag == "li":
            self.flush()
            if self.lists:
                self.lists[-1].items.append(Item([]))
        elif tag in _BREAKS:
            self.flush()
        elif tag in ("td", "th") and self.runs:
            self.runs.append(Run("  "))
        if tag in _MARKS:
            self.roles.append(_MARKS[tag])

    def handle_endtag(self, tag):
        if tag in _MARKS and _MARKS[tag] in self.roles:
            self.roles.remove(_MARKS[tag])
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.hrefs:
            self.hrefs.pop()
            if "link" in self.roles:
                self.roles.remove("link")
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = None
        elif tag == "pre" and self.pre is not None:
            self.out.append(Code(self.pre.strip("\n"), None))
            self.pre = None
        elif tag in ("ul", "ol") and self.lists:
            self.flush()
            done = self.lists.pop()
            if self.lists and self.lists[-1].items:
                self.lists[-1].items[-1].blocks.append(done)
            else:
                self.out.append(done)
        elif tag in _BREAKS or tag == "li":
            self.flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.pre is not None:
            self.pre += data
            return
        text = re.sub(r"\s+", " ", data)
        if text and not (text == " " and not self.runs):
            self.runs.append(Run(text, tuple(self.roles), self.hrefs[-1] if self.hrefs else None))


def parse_fragment(text, reader):
    parser = _Fragment(reader)
    parser.feed(text)
    parser.close()
    parser.flush()
    return parser.out + [x for x in parser.lists if x.items]
