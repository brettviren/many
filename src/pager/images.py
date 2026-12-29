"""Image probing, sizing and conversion to PNG for the terminal."""

import os
import re
import struct
from functools import lru_cache

from .errors import PagerError, ToolError

_UNITS = {"": 1.0, "px": 1.0, "pt": 96 / 72, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4, "pc": 16.0}


# Names of formats, as `probe` gives them, that differ from the usual ones.
_NAMES = {"jpeg": "jpg", "mpo": "jpg"}
_MIMES = {"jpg": "image/jpeg", "svg": "image/svg+xml", "pdf": "application/pdf", "ico": "image/x-icon"}


def name_of(fmt):
    return _NAMES.get(fmt, fmt)


def read_image(path, name):
    """The ``(MIME type, bytes)`` of an image file, given the name of its format."""
    with open(path, "rb") as fp:
        return _MIMES.get(name, f"image/{name}"), fp.read()


class ImageRef:
    """An image placed in the view, occupying `cols` by `rows` cells.

    `load` returns the path of a PNG file and may be slow, so the viewer calls
    it off the main thread the first time that the image becomes visible.
    """

    __slots__ = ("key", "cols", "rows", "load", "label")

    def __init__(self, key, cols, rows, load, label=""):
        self.key = key
        self.cols = cols
        self.rows = rows
        self.load = load
        self.label = label


def svg_size(data):
    """Natural size of an SVG in pixels."""
    m = re.search(rb"<svg\b[^>]*>", data, re.S)
    if not m:
        raise PagerError("no svg element")
    tag = m[0].decode("utf-8", "replace")

    def length(name):
        v = re.search(rf"\s{name}\s*=\s*[\"']\s*([\d.]+)\s*([a-z%]*)", tag)
        return float(v[1]) * _UNITS[v[2]] if v and v[2] in _UNITS and float(v[1]) > 0 else None

    w, h = length("width"), length("height")
    box = re.search(r"viewBox\s*=\s*[\"']\s*[-\d.e]+[\s,]+[-\d.e]+[\s,]+([\d.e]+)[\s,]+([\d.e]+)", tag)
    if box and float(box[1]) > 0 and float(box[2]) > 0:
        bw, bh = float(box[1]), float(box[2])
        if w is None and h is None:
            w, h = bw, bh
        w = w or h * bw / bh
        h = h or w * bh / bw
    return w or 300.0, h or 150.0


def probe(path):
    """Return ``(width, height, format)`` in pixels."""
    stat = os.stat(path)
    return _probe(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(256)
def _probe(path, _mtime, _size):
    with open(path, "rb") as fp:
        head = fp.read(4096)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        w, h = struct.unpack(">II", head[16:24])
        return w, h, "png"
    if head.startswith(b"%PDF-"):
        w, h = pdf_sizes(path)[0]
        return w * 96 / 72, h * 96 / 72, "pdf"
    if b"<svg" in head or path.lower().endswith(".svg"):
        with open(path, "rb") as fp:
            w, h = svg_size(fp.read(1 << 20))
        return w, h, "svg"
    from PIL import Image

    try:
        with Image.open(path) as im:
            w, h = im.size
            if im.getexif().get(274, 1) >= 5:  # rotated by its orientation tag
                w, h = h, w
            return w, h, (im.format or "").lower()
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise PagerError(f"{os.path.basename(path)}: {err}") from None


def pdf_sizes(path):
    """Page sizes in points."""
    from .tools import run

    out = run(["pdfinfo", "-f", "1", "-l", "100000", path], timeout=20).decode("utf-8", "replace")
    sizes = re.findall(r"^Page.*?size:\s+([\d.]+) x ([\d.]+)", out, re.M)
    turns = re.findall(r"^Page.*?rot:\s+(\d+)", out, re.M) or ["0"] * len(sizes)
    if not sizes:
        raise ToolError("pdfinfo found no pages")
    return [
        (float(h), float(w)) if int(r) % 180 else (float(w), float(h)) for (w, h), r in zip(sizes, turns, strict=False)
    ]


def pdf_text(path):
    """Text of each page, for searching."""
    from .tools import run

    try:
        out = run(["pdftotext", "-layout", path, "-"], timeout=60).decode("utf-8", "replace")
    except ToolError:
        return []
    return out.split("\f")


def smart_size(w, h, cell, max_cols, max_rows, upscale=3.0, small=0.25, screen=None, dpi_scale=True):
    """Choose a display size in cells for an image of `w` by `h` pixels.

    Large images shrink to the space available.  Small ones grow by at most
    `upscale` and to no more than the fraction `small` of the screen.
    """
    cw, ch = cell
    room_w, room_h = max_cols * cw, max_rows * ch
    screen_w, screen_h = screen or (room_w, room_h)
    factor = max(1.0, ch / 20) if dpi_scale else 1.0
    grown = min(upscale, small * screen_w / w, small * screen_h / h)
    factor = max(factor, grown)
    factor = min(factor, room_w / w, room_h / h)
    cols = min(max(1, round(w * factor / cw)), max_cols)
    # The terminal keeps the aspect ratio given only a width, so rows follow.
    rows = max(1, -(-int(h * cols * cw / w) // ch))
    while rows > max_rows and cols > 1:
        cols -= 1
        rows = max(1, -(-int(h * cols * cw / w) // ch))
    return cols, rows


def to_png(cache, path, width, invert=False, page=None, resolution=1.0):
    """Return the path of a PNG of the image, about `width` pixels wide."""
    from .cache import digest

    w, h, fmt = (0, 0, "pdf") if page else probe(path)
    if fmt == "png" and not invert and w <= max(2.5 * width, 1200):
        return path
    stat = os.stat(path)
    want = max(1, round(width * resolution))
    key = digest("png", path, stat.st_mtime_ns, stat.st_size, want, invert, page)

    def make(out):
        if fmt == "pdf":
            _pdf_page(path, page or 1, want, out)
        elif fmt == "svg":
            _svg(path, want, out)
        else:
            _raster(path, want, out)
        if invert:
            _invert(out)

    return cache.file(key, ".png", make)


def _svg(path, width, out):
    from .tools import have, run

    if have("rsvg-convert"):
        run(["rsvg-convert", "--unlimited", "-w", str(width), "-a", "-o", out, path], timeout=30)
    elif have("resvg"):
        run(["resvg", "-w", str(width), path, out], timeout=30)
    elif have("inkscape"):
        run(["inkscape", "-w", str(width), "-o", out, path], timeout=60)
    elif have("magick"):
        run(["magick", "-background", "none", "-density", "192", path, "-resize", str(width), out], timeout=60)
    else:
        raise ToolError("showing SVG needs rsvg-convert, resvg, inkscape or ImageMagick")


def _pdf_page(path, page, width, out):
    from .tools import have, run

    if have("pdftoppm"):
        stem = out.removesuffix(".png")
        n = str(page)
        run(
            [
                "pdftoppm",
                "-png",
                "-singlefile",
                "-f",
                n,
                "-l",
                n,
                "-scale-to-x",
                str(width),
                "-scale-to-y",
                "-1",
                path,
                stem,
            ]
        )
    elif have("mutool"):
        run(["mutool", "draw", "-q", "-w", str(width), "-o", out, path, str(page)])
    else:
        raise ToolError("showing PDF needs pdftoppm (poppler) or mutool")


def _raster(path, width, out):
    from PIL import Image, ImageOps

    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "PA") else "RGB")
            if im.width > width:
                im = im.resize((width, max(1, round(im.height * width / im.width))), Image.Resampling.LANCZOS)
            im.save(out, "PNG", compress_level=1)
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise PagerError(f"{os.path.basename(path)}: {err}") from None


def flatten(source, out):
    """Copy a PNG, putting white behind anything transparent."""
    from PIL import Image

    with Image.open(source) as im:
        im = im.convert("RGBA")
        ground = Image.new("RGBA", im.size, "white")
        Image.alpha_composite(ground, im).convert("RGB").save(out, "PNG")


def _invert(path):
    """Invert lightness but keep hue, so figures stay recognizable."""
    from PIL import Image, ImageChops, ImageOps

    with Image.open(path) as im:
        alpha = im.getchannel("A") if im.mode == "RGBA" else None
        h, s, v = ImageOps.invert(im.convert("RGB")).convert("HSV").split()
        h = ImageChops.add_modulo(h, Image.new("L", h.size, 128))
        out = Image.merge("HSV", (h, s, v)).convert("RGB")
        if alpha:
            out.putalpha(alpha)
        out.save(path, "PNG", compress_level=1)
