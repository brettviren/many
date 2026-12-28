"""Remote images, which are downloaded only when the user asks for it."""

import os
import re

from .errors import PagerError

SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".ico", ".avif")
_MAX_BYTES = 50_000_000


def is_remote(target):
    return bool(target) and re.match(r"https?://", target, re.I) is not None


def suffix_of(url):
    """Image file extension of a URL's path, or None if it has no such."""
    from urllib.parse import unquote, urlsplit

    try:
        path = unquote(urlsplit(url).path)
    except ValueError:
        return None
    suffix = os.path.splitext(path)[1].lower()
    return suffix if suffix in SUFFIXES else None


def image_urls(runs):
    """Remote images that runs show or link to, without repeats."""
    found = {}
    for run in runs or ():
        for target in (run.image, run.href):
            if is_remote(target) and suffix_of(target):
                found[target] = True
                break
    return list(found)


def document_urls(blocks):
    """Remote images of a document that `pager.layout` has a place for."""
    from .doc import Heading, List, Para, Quote, Table

    found = {}
    for block in blocks:
        if isinstance(block, Para | Heading):
            found.update(dict.fromkeys(image_urls(block.runs)))
        elif isinstance(block, Table):
            for row in (*block.head, *block.rows):
                for cell in row:
                    found.update(dict.fromkeys(image_urls(cell)))
        elif isinstance(block, Quote):
            found.update(dict.fromkeys(document_urls(block.blocks)))
        elif isinstance(block, List):
            for item in block.items:
                found.update(dict.fromkeys(document_urls(item.blocks)))
    return list(found)


def fetch(cache, url, timeout):
    """Download an image, or take it from the cache, and return its path."""
    from .cache import digest

    def make(path):
        from http.client import HTTPException
        from urllib.error import HTTPError, URLError
        from urllib.parse import quote
        from urllib.request import Request, urlopen

        from .images import probe

        name = url.partition("?")[0].rpartition("/")[2]
        # Documents often hold spaces and other characters that need escapes.
        request = Request(quote(url, safe="%/:=&?~#+!$,;'@()*[]"), headers={"User-Agent": "pager"})
        try:
            with urlopen(request, timeout=timeout) as reply:
                data = reply.read(_MAX_BYTES + 1)
        except HTTPError as err:
            raise PagerError(f"{name}: {err.code} {err.reason}") from None
        except (URLError, OSError, ValueError, HTTPException) as err:
            raise PagerError(f"{name}: {getattr(err, 'reason', None) or err}") from None
        if len(data) > _MAX_BYTES:
            raise PagerError(f"{name}: larger than {_MAX_BYTES // 1_000_000} MB")
        with open(path, "wb") as fp:
            fp.write(data)
        try:
            probe(path)
        except PagerError:
            raise PagerError(f"{name}: not an image") from None

    return cache.file(digest("remote", url), suffix_of(url) or ".img", make)
