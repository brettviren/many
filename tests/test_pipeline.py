import shutil

import pytest

from pager import pipeline
from pager.config import Config
from pager.detect import detect
from pager.doc import Document
from pager.errors import PagerError
from pager.source import Source


def render(ctx, path, wanted=None):
    source = Source(str(path))
    ctx.filetype = detect(source, None, ctx.cfg.table("types"))
    name, stages = pipeline.choose(ctx, ctx.filetype.key, wanted)
    return name, pipeline.run(ctx, source, stages)


def test_every_builtin_stage_exists():
    for found in pipeline.PIPELINES.values():
        for stages in found.values():
            for name in stages:
                assert pipeline.find_stage(Config(), name).doc


def test_default_and_choice(ctx, tmp_path):
    path = tmp_path / "a.md"
    path.write_text("# hi\n")
    name, content = render(ctx, path)
    assert name == "native" and isinstance(content, Document)
    name, content = render(ctx, path, "source")
    assert name == "source" and content.line(0).text == "# hi"
    ctx.cfg.set("pipelines.markdown", "source")
    assert render(ctx, path)[0] == "source"
    with pytest.raises(PagerError, match="available: native"):
        render(ctx, path, "nonsense")


def test_custom_stage_and_pipeline(ctx, tmp_path):
    path = tmp_path / "a.shout"
    path.write_text("word\n")
    ctx.cfg.set("types.*.shout", "shout")
    ctx.cfg.set("stages.upper", {"command": ["sh", "-c", "tr a-z A-Z < {in}"], "output": "md"})
    ctx.cfg.set("custom_pipelines.loud", {"input": "shout", "stages": ["upper"]})
    assert render(ctx, path)[0] == "source"
    ctx.cfg.set("pipelines.shout", "loud")
    name, content = render(ctx, path)
    assert name == "loud" and content.blocks[0].runs[0].text == "WORD"


def test_missing_program_falls_back(ctx, tmp_path, monkeypatch):
    path = tmp_path / "a.html"
    path.write_text("<html><body>x</body></html>")
    monkeypatch.setattr(pipeline, "have", lambda program: False)
    assert render(ctx, path)[0] == "source"
    with pytest.raises(PagerError, match="needs pandoc"):
        render(ctx, path, "pandoc")


def test_cache_limits(ctx):
    for i in range(5):
        ctx.cache.put(f"k{i}", b"x" * 100)
    assert ctx.cache.get("k1") == b"x" * 100
    ctx.cache.prune(250)
    assert ctx.cache.usage()[0] == 2
    ctx.cache.prune(-1)
    assert ctx.cache.usage()[0] == 0


@pytest.mark.skipif(not shutil.which("dot"), reason="needs GraphViz")
def test_diagram(ctx):
    job = ctx.diagram("graph { a -- b }", "dot")
    assert job.error is None and open(job.path).read().count("<svg") == 1
    assert "syntax error" in ctx.diagram("graph {", "dot").error


@pytest.mark.skipif(not shutil.which("mmdr"), reason="needs mmdr")
@pytest.mark.parametrize("theme", ["default", "ansi"])
def test_mermaid(ctx, theme):
    ctx.set_theme(theme)
    job = ctx.diagram("flowchart LR\n A[One] --> B[Two]\n", "mermaid")
    assert job.error is None
    svg = open(job.path).read()
    assert "One" in svg and ctx.foreground in svg
    assert "Mermaid" in ctx.diagram("nonsense", "mermaid").error


def test_mermaid_with_the_options_of_mmdc(ctx, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "pager.tools.run", lambda command, *a, **kw: seen.extend(command) or open(seen[seen.index("-o") + 1], "w")
    )
    ctx.cfg.set("diagram.mermaid", ["npx", "mmdc"])
    ctx.diagram("graph LR\n A --> B", "mermaid")
    assert seen[:3] == ["npx", "mmdc", "-q"] and "-c" not in seen
