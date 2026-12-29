#!/usr/bin/env python3
"""Make the HTML pages of docs/ from the markdown files, with pandoc.

Each page is written beside its source, except that README.md becomes
docs/README.html.  The pages under a folder's index.md are ordered as it links
to them.  Links between markdown files become links between pages, and links to
files outside docs/ go to the repository.  Links that lead nowhere are errors.

`uv build` runs this, see hatch_build.py.
"""

import argparse
import html
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent.parent
HOME = "docs/index.md"

PAGE = Template("""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="scripts/docs.py">
<title>$title</title>
<meta name="description" content="$description">
<link rel="icon" type="image/svg+xml" href="${top}logo.svg">
<link rel="stylesheet" href="${top}style/site.css">
</head>
<body class="$kind">
<a class="skip" href="#text">Skip to the text</a>
<header>
<a class="brand" href="${top}index.html"><img src="${top}logo.svg" alt="" width="36" height="36">many</a>
<nav class="crumbs" aria-label="Breadcrumbs">$crumbs</nav>
<a class="repo" href="$repo">Repository</a>
</header>
<details class="tree" open>
<summary>Contents</summary>
<nav aria-label="Contents">
$tree
</nav>
</details>
<main id="text">
$body</main>
<footer>
<a class="source" href="$source">$path</a>
<nav aria-label="Neighbours">$neighbours</nav>
</footer>
<script>if (innerWidth < 960) document.querySelector(".tree").open = false</script>
</body>
</html>
""")


class DocsError(Exception):
    pass


def run(command, text):
    done = subprocess.run(command, input=text, capture_output=True, encoding="utf-8")
    if done.returncode:
        raise DocsError(f"{command[0]}: {done.stderr.strip()}")
    return done.stdout


def nodes(tree, *kinds):
    """All nodes of some kinds in a pandoc document, in order."""
    if isinstance(tree, dict):
        if tree.get("t") in kinds:
            yield tree
        tree = list(tree.values())
    if isinstance(tree, list):
        for item in tree:
            yield from nodes(item, *kinds)


def plain(tree):
    """The text of a part of a pandoc document."""
    words = nodes(tree, "Str", "Space", "SoftBreak", "Code")
    return "".join(n["c"] if n["t"] == "Str" else n["c"][1] if n["t"] == "Code" else " " for n in words)


class Page:
    def __init__(self, source):
        self.source = source  # as all paths here, relative to the root and with /
        out = "docs/README.md" if source == "README.md" else source
        self.out = out[: -len(".md")] + ".html"
        self.is_index = posixpath.basename(source) == "index.md"
        self.doc = json.loads(run(["pandoc", "-f", "gfm", "-t", "json"], (ROOT / source).read_text("utf-8")))
        self.headings = [(h["c"][0], h["c"][1][0], plain(h["c"][2])) for h in nodes(self.doc, "Header")]
        if not self.headings:
            raise DocsError(f"{source}: no heading")
        self.title = "README" if source == "README.md" else self.headings[0][2]
        self.anchors = {ident for _, ident, _ in self.headings}
        self.parent = None
        self.children = []

    def resolve(self, target):
        """The file that a relative link in this page leads to, and its #fragment."""
        path, hash_, fragment = target.partition("#")
        found = posixpath.normpath(posixpath.join(posixpath.dirname(self.source), path)) if path else self.source
        if (ROOT / found).is_dir() and (ROOT / found / "index.md").is_file():
            found += "/index.md"
        return found, hash_ + fragment

    def relative(self, path):
        return posixpath.relpath(path, posixpath.dirname(self.out))


def is_relative(target):
    return not re.match(r"[a-z][a-z0-9+.-]*:|/", target, re.I)


class Site:
    def __init__(self):
        with open(ROOT / "pyproject.toml", "rb") as fp:
            project = tomllib.load(fp)["project"]
        self.repo = project["urls"]["Repository"]
        self.description = project["description"]
        found = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*.md"))
        self.pages = {source: Page(source) for source in ["README.md", *found]}
        if HOME not in self.pages:
            raise DocsError(f"{HOME} is missing")
        for page in self.pages.values():
            page.parent = self.parent_of(page)
            if page.parent:
                page.parent.children.append(page)
        for page in self.pages.values():
            linked = [page.resolve(n["c"][2][0])[0] for n in nodes(page.doc, "Link") if is_relative(n["c"][2][0])]
            page.children.sort(key=lambda c: linked.index(c.source) if c.source in linked else len(linked))
        self.order = list(self.walk(self.pages[HOME]))

    def parent_of(self, page):
        if page.source == HOME:
            return None
        folder = posixpath.dirname(page.out)
        if page.is_index:
            folder = posixpath.dirname(folder)
        while f"{folder}/index.md" not in self.pages:
            folder = posixpath.dirname(folder)
        return self.pages[f"{folder}/index.md"]

    def walk(self, page):
        yield page
        for child in page.children:
            yield from self.walk(child)

    def link(self, page, target):
        """The target of a link in `page`, changed to suit its HTML."""
        if not is_relative(target):
            return target
        path, fragment = page.resolve(target)
        to = self.pages.get(path)
        if not (ROOT / path).exists() or (to and fragment and fragment[1:] not in to.anchors):
            raise DocsError(f"{page.source}: nothing at {target}")
        if to:
            return fragment if to is page and fragment else page.relative(to.out) + fragment
        if path.startswith("docs/") and (ROOT / path).is_file():
            return page.relative(path) + fragment
        return f"{self.repo}/blob/master/{path}{fragment}"

    def body(self, page):
        doc = json.loads(json.dumps(page.doc))
        for node in nodes(doc, "Link", "Image"):
            node["c"][2][0] = self.link(page, node["c"][2][0])
        for node in nodes(doc, "Para"):
            if [n["t"] for n in node["c"]] == ["Image"] and node["c"][0]["c"][2][0].endswith(".png"):
                # A screenshot, which leads to itself at full size.
                image = node["c"][0]
                node["c"] = [{"t": "Link", "c": [["", ["shot"], []], [image], [image["c"][2][0], ""]]}]
        for node in nodes(doc, "CodeBlock"):
            if node["c"][0][1] == ["dot"] and shutil.which("dot"):
                node["t"], node["c"] = "RawBlock", ["html", draw(node["c"][1])]
        return run(["pandoc", "-f", "json", "-t", "html5", "--wrap=preserve"], json.dumps(doc))

    def tree(self, page, at):
        """The contents as nested lists, seen from `page`."""
        out = []
        for child in at.children:
            here = ' aria-current="page"' if child is page else ""
            out.append(f'<li><a href="{page.relative(child.out)}"{here}>{html.escape(child.title)}</a>')
            if child is page and not child.children:
                parts = [f'<li><a href="#{i}">{html.escape(t)}</a></li>' for n, i, t in child.headings if n == 2]
                out.append(f'<ul class="parts">{"".join(parts)}</ul>' if parts else "")
            out.append(self.tree(page, child) if child.children else "")
            out.append("</li>")
        return f"<ul>{''.join(out)}</ul>"

    def html(self, page):
        def anchor(to, text, rel=""):
            rel = f' rel="{rel}"' if rel else ""
            return f'<a href="{page.relative(to.out)}"{rel}>{text}</a>'

        above, up = [], page.parent
        while up:
            above.insert(0, anchor(up, "docs" if up.source == HOME else html.escape(up.title)))
            up = up.parent
        at = self.order.index(page)
        near = []
        if at:
            near.append(anchor(self.order[at - 1], f"← <span>{html.escape(self.order[at - 1].title)}</span>", "prev"))
        if page.parent:
            near.append(anchor(page.parent, "↑ up"))
        if at + 1 < len(self.order):
            near.append(anchor(self.order[at + 1], f"<span>{html.escape(self.order[at + 1].title)}</span> →", "next"))
        home = page.source == HOME
        return PAGE.substitute(
            title="many" if home else f"{html.escape(page.title)} · many",
            description=html.escape(self.description),
            top=page.relative("docs") + "/",
            kind="home" if home else "page",
            crumbs=" / ".join([*above, f"<b>{html.escape('docs' if home else page.title)}</b>"]),
            repo=self.repo,
            tree=self.tree(page, self.pages[HOME]),
            body=self.body(page),
            source=f"{self.repo}/blob/master/{page.source}",
            path=page.source,
            neighbours="".join(near),
        )


def draw(code):
    """An SVG element for a diagram, without the parts that differ between versions of dot."""
    options = ["-Gbgcolor=transparent", "-Nfontname=monospace", "-Nfontsize=12"]
    svg = run(["dot", "-Tsvg", *options], code)
    svg = re.sub(r"<!--.*?-->\n?", "", svg[svg.index("<svg") :], flags=re.S)
    return f'<div class="diagram">{svg}</div>'


def build(to=ROOT):
    """Write all pages below the folder `to`.  Return their paths."""
    site = Site()
    pages = {page.out: site.html(page) for page in site.order}
    for path, text in pages.items():
        out = Path(to, path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, "utf-8")
    return sorted(pages)


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.parse_args()
    try:
        made = build()
    except (DocsError, OSError) as err:
        sys.exit(f"docs: {err}")
    print("\n".join(made))
    for path in sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*.html")):
        if path not in made:
            print(f"docs: {path} has no source; remove it?", file=sys.stderr)


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
