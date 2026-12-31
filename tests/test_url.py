"""URLs given in place of files."""

import gzip
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from many.detect import detect
from many.doc import Image, Para
from many.errors import PagerError
from many.parse import markdown, org
from many.remote import resolve, resolve_links
from many.source import open_source


class Web:
    """A server of `pages`: path to (content, headers), or to where it redirects."""

    def __init__(self):
        self.pages, self.asked = {}, []
        web = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                web.asked.append(self.path)
                page = web.pages.get(self.path)
                if page is None:
                    return self.send_error(404)
                if isinstance(page, str):
                    self.send_response(302)
                    self.send_header("Location", page)
                    return self.end_headers()
                body, headers = page
                self.send_response(200)
                for name, value in {"Content-Length": len(body), **headers}.items():
                    self.send_header(name, str(value))
                self.end_headers()
                return self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def put(self, path, body, kind=None, **headers):
        body = body.encode() if isinstance(body, str) else body
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        self.pages[path] = body, {**({"Content-Type": kind} if kind else {}), **headers}
        return self.url + path

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def web():
    made = Web()
    yield made
    made.close()


HTML = "<!-- x -->\n<html><body><h1>Hi</h1></body></html>"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(20)


@pytest.mark.parametrize(
    "path, body, mime, kind",
    [
        ("/a.md", "x\n", "text/plain", "markdown"),
        ("/a.md?raw=1#top", "x\n", None, "markdown"),
        ("/a.org", "x\n", "text/html", "org"),  # a server with a wrong default
        ("/blob/a.md", HTML, "text/html; charset=utf-8", "html"),
        ("/wiki/Node.js", HTML, "text/html", "html"),
        ("/", HTML, "text/html", "html"),
        ("/doc", "x\n", "text/markdown", "markdown"),
        ("/pdf/2401.12345", b"%PDF-1.5\n\0", "application/pdf", "pdf"),
        ("/pdf/2401.1", b"%PDF-1.5\n\0", "application/pdf", "pdf"),
        ("/image.php?id=3", PNG, "image/png", "image"),
        ("/api", '{"a": 1', "application/json", "json"),
        ("/style", "a {}", "text/css", "css"),
        ("/a.py", "x", "application/octet-stream", "python"),
        ("/none", "x", None, "text"),
    ],
)
def test_detection(web, path, body, mime, kind):
    web.put(path.partition("#")[0], body, mime)
    assert detect(open_source(web.url + path)).key == kind


def test_name_after_redirection_or_from_the_server(web):
    web.pages["/latest"] = "/files/v1.2/notes.md"
    web.put("/files/v1.2/notes.md", "x\n")
    source = open_source(web.url + "/latest")
    assert source.display_name == "notes.md" and source.title == "latest"
    assert source.base == web.url + "/files/v1.2/notes.md"
    named = web.put("/get", "x\n", Content_Disposition='attachment; filename="b.org"')
    assert detect(open_source(named)).key == "org"


def test_packed_and_encoded_content(web):
    packed = gzip.compress(b"# hi\n")
    source = open_source(web.put("/a.md.gz", packed, "application/gzip"))
    assert (source.text(), source.display_name, source.body) == ("# hi\n", "a.md", packed)
    source = open_source(web.put("/a.md", packed, Content_Encoding="gzip"))
    assert (source.text(), source.body) == ("# hi\n", b"# hi\n")
    greek = "αβγ"
    assert open_source(web.put("/g", greek.encode("iso-8859-7"), "text/plain; charset=iso-8859-7")).text() == greek
    assert open_source(web.put("/u", greek, "text/plain; charset=iso-8859-1")).text() == greek
    assert open_source(web.put("/w", b"\xff", "text/plain; charset=wrong")).text() == "ÿ"


def test_errors_name_the_url(web):
    with pytest.raises(PagerError, match=r"http://.*/absent: 404 Not Found"):
        open_source(web.url + "/absent")
    with pytest.raises(PagerError, match="connection was lost|IncompleteRead"):
        open_source(web.put("/short", "abc", Content_Length=10))
    with pytest.raises(PagerError, match="http://127.0.0.1:1/: "):
        open_source("http://127.0.0.1:1/")
    with pytest.raises(PagerError, match="not a file of this host"):
        open_source("file://elsewhere/a.md")


def test_file_url(tmp_path):
    (tmp_path / "a b.md").write_text("x\n")
    source = open_source((tmp_path / "a b.md").as_uri())
    assert source.path == str(tmp_path / "a b.md") and detect(source).key == "markdown"


def test_relative_links():
    base = "https://e.com/d/a.md"
    assert resolve(base, "b.md") == "https://e.com/d/b.md"
    assert resolve(base, "//f.com/x") == "https://f.com/x"
    for same in ("#part", "", "mailto:a@b.c", "https://f.com/x", "//[x"):
        assert resolve(base, same) == same

    text = "[l](b.md) [i](#i) ![p](../p.png)\n\n![q](q.png)\n\n| t |\n|---|\n| [c](/c) |\n\n![f](file:///etc/f.png)\n"
    blocks = markdown.parse(text, base).blocks
    resolve_links(blocks, base)
    runs = [r for r in blocks[0].runs if r.href]
    assert [r.href for r in runs] == ["https://e.com/d/b.md", "#i", "https://e.com/p.png"]
    assert runs[2].image == "https://e.com/p.png"
    assert isinstance(blocks[1], Para) and blocks[1].runs[0].image == "https://e.com/d/q.png"
    assert blocks[2].rows[0][0][0].href == "https://e.com/c"
    assert not (isinstance(blocks[3], Image) and blocks[3].path.startswith("/"))

    text = "[[file:p.png]] [[file:b.org][b]] [[./c.org][c]] [[Heading][h]] [[id:x][i]] [[~/p.png]]\n"
    runs = [r for r in org.parse(text, "https://e.com/d/a.org").blocks[0].runs if r.href]
    assert runs[0].image == runs[0].href == "https://e.com/d/p.png"
    assert [r.href for r in runs[1:5]] == ["https://e.com/d/b.org", "https://e.com/d/c.org", "Heading", "id:x"]
    assert runs[5].image == "https://e.com/d/~/p.png"


def test_native_formats_need_no_file(web, ctx, monkeypatch):
    from many import pipeline
    from many.app import Job
    from many.viewer import FileState

    monkeypatch.setattr(pipeline, "_as_file", None)
    for path, body in (("/a.md", "x"), ("/a.org", "x"), ("/a.py", "x"), ("/a.txt", "x"), ("/a.bin", b"\0")):
        source = open_source(web.put(path, body))
        assert Job(ctx, FileState(source, detect(source))).run()


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
def test_html_page(web, ctx, monkeypatch):
    from many import pipeline
    from many.app import Job
    from many.viewer import FileState

    monkeypatch.setattr(pipeline, "_as_file", None)
    page = '<html><body><p>See <a href="b">b</a></p><p><img src="/p.png" alt="p"></p></body></html>'
    source = open_source(web.put("/d/a", page, "text/html"))
    blocks = Job(ctx, FileState(source, detect(source))).run().blocks
    assert blocks[0].runs[-1].href == web.url + "/d/b"
    assert blocks[1].runs[0].image == web.url + "/p.png"


def test_viewing(pager, web, tmp_path):
    from PIL import Image as Picture

    Picture.new("RGB", (64, 64), "red").save(tmp_path / "p.png")
    web.put("/d/p.png", (tmp_path / "p.png").read_bytes(), "image/png")
    url = web.put("/d/a.md", "# One\n\n![pic](p.png)\n\n[l](b.md)\n")
    p = pager(url, graphics=True, rows=30).wait("One").wait("a.md")
    assert web.asked == ["/d/a.md"] and p.visible == 0
    assert f"\x1b]8;;{web.url}/d/b.md\x1b".encode() in p.raw
    p.press("D").wait(lambda p: p.visible == 1)
    p.press("W").wait("Can not watch a URL")
    p.press("v").wait("Can not edit a URL")
    web.put("/d/a.md", "# Two\n")
    p.press("R").wait("Two")
    del web.pages["/d/a.md"]
    p.press("R").wait("404")
    assert "Two" in p.text
    p.press("q")
    assert p.finish() == 0


def test_viewing_an_image(pager, web, tmp_path):
    from PIL import Image as Picture

    Picture.new("RGB", (64, 64), "red").save(tmp_path / "p.png")
    url = web.put("/show?p=1", (tmp_path / "p.png").read_bytes(), "image/png")
    pager(url, graphics=True, rows=30).wait(lambda p: p.visible == 1).wait("show")


def test_reload_while_another_file_is_shown(pager, web, tmp_path):
    (tmp_path / "b.txt").write_text("other\n")
    url = web.put("/a.txt", "old\n")
    p = pager(url, "b.txt").wait("old")
    web.put("/a.txt", "new\n")
    p.press("Rh").wait("Key bindings").press("q").wait("new")
    web.put("/a.txt", "newer\n")
    p.press("R:n").wait("other").press(":p").wait("newer")


def test_copies_content_when_output_is_no_terminal(web, tmp_path):
    import subprocess
    import sys

    packed = gzip.compress(b"x\n")
    urls = [web.put("/a.gz", packed), web.url + "/absent", web.put("/b.md", "# b\n")]
    done = subprocess.run([sys.executable, "-m", "many", *urls], capture_output=True)
    assert done.stdout == packed + b"# b\n" and done.returncode == 1 and b"404" in done.stderr


def test_info(web):
    from click.testing import CliRunner

    from many.cli import main

    result = CliRunner().invoke(main, ["info", web.put("/x", "x", "text/markdown")])
    assert "/x: markdown" in result.output and "Content-Type text/markdown" in result.output


def test_pdf_goes_through_a_file(web, ctx, tmp_path):
    from PIL import Image as Picture

    from many.app import Job
    from many.tools import have
    from many.viewer import FileState

    if not have("pdfinfo"):
        pytest.skip("needs pdfinfo")
    Picture.new("RGB", (100, 100), "red").save(tmp_path / "p.pdf")
    source = open_source(web.put("/1", (tmp_path / "p.pdf").read_bytes(), "application/pdf"))
    ctx.caps.graphics = True
    assert len(Job(ctx, FileState(source, detect(source))).run().blocks) == 1
