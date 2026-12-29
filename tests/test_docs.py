"""The HTML pages of docs/."""

import importlib.util
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("docs_script", ROOT / "scripts/docs.py")
docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(docs)

pytestmark = pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")


def test_pages_link_to_each_other(tmp_path):
    made = docs.build(tmp_path)
    assert {"docs/index.html", "docs/README.html", "docs/howto/index.html"} <= set(made)
    ids = {p: set(re.findall(r'\bid="([^"]+)"', (tmp_path / p).read_text())) for p in made}
    reached = set()
    for page in made:
        for target in re.findall(r'(?:href|src)="([^"]+)"', (tmp_path / page).read_text()):
            if ":" in target:
                continue
            path, _, fragment = target.partition("#")
            to = (tmp_path / page).parent.joinpath(path).resolve() if path else tmp_path.resolve() / page
            name = to.relative_to(tmp_path.resolve()).as_posix()
            assert name in made or (ROOT / name).is_file(), f"{page}: {target}"
            assert not name.endswith(".md"), f"{page}: {target}"
            if fragment:
                assert fragment in ids[name], f"{page}: {target}"
            reached.add(name)
    assert set(made) <= reached


def test_links_are_changed():
    site = docs.Site()
    readme, guide = site.pages["README.md"], site.pages["docs/howto/diagrams.md"]
    assert site.link(readme, "docs/design.md") == "design.html"
    assert site.link(readme, "docs/howto/") == "howto/index.html"
    assert site.link(readme, "LICENSE") == f"{site.repo}/blob/master/LICENSE"
    assert site.link(guide, "navigate.md#mouse") == "navigate.html#mouse"
    assert site.link(guide, "https://example.com/a.md") == "https://example.com/a.md"
    for wrong in ("absent.md", "navigate.md#absent"):
        with pytest.raises(docs.DocsError):
            site.link(guide, wrong)
