"""Content on the web: documents that the user names, and their images on request."""

import os
import re

from .errors import PagerError

SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".ico", ".avif")
_MAX_BYTES = 50_000_000


def is_remote(target):
    return isinstance(target, str) and re.match(r"https?://", target, re.I) is not None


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
    """Remote images of a document that `many.layout` has a place for."""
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


def resolve(base, target):
    """The URL that a link in the document at the URL `base` leads to."""
    from urllib.parse import urljoin

    if target[:1] in ("", "#") or re.match(r"[a-zA-Z][\w+.-]*:", target):
        return target
    try:
        return urljoin(base, target)
    except ValueError:
        return target


def resolve_links(part, base):
    """Make relative links in blocks absolute, given the URL of the document."""
    from .doc import Block, Run

    if isinstance(part, Block):
        for name in part.fields:
            resolve_links(getattr(part, name), base)
    elif isinstance(part, list):
        for n, item in enumerate(part):
            if not isinstance(item, Run):
                resolve_links(item, base)
            elif item.href:
                part[n] = item._replace(href=resolve(base, item.href))


def download(url, timeout, limit, name):
    """Return ``(content, URL after redirection, headers)``.

    `name` is what messages call it and `limit` is the most bytes to accept.
    """
    from http.client import HTTPException
    from urllib.error import HTTPError, URLError
    from urllib.parse import quote, urlsplit
    from urllib.request import Request, urlopen

    from .width import clean

    parts, size = [], 0
    try:
        # Documents often hold spaces and other characters that need escapes.
        split = urlsplit(url)
        url = split._replace(netloc=split.netloc.encode("idna").decode()).geturl()
        request = Request(quote(url, safe="%/:=&?~#+!$,;'@()*[]"), headers={"User-Agent": "many"})
        with urlopen(request, timeout=timeout) as reply:
            while size <= limit and (part := reply.read(1 << 20)):
                parts.append(part)
                size += len(part)
            if size <= limit and reply.length:
                raise PagerError(f"{name}: the connection was lost")
            data, where, headers = b"".join(parts), reply.url, reply.headers
    except HTTPError as err:
        raise PagerError(clean(f"{name}: {err.code} {err.reason}")) from None
    except (URLError, OSError, ValueError, HTTPException) as err:
        raise PagerError(clean(f"{name}: {getattr(err, 'reason', None) or err}")) from None
    if size > limit:
        raise PagerError(f"{name}: larger than {limit // 1_000_000} MB")
    if headers.get("Content-Encoding", "").lower() in ("gzip", "x-gzip"):
        data = _gunzip(data, limit, name)  # not asked for, but some servers do it
    return data, where, headers


def _gunzip(data, limit, name):
    import gzip
    import io
    import zlib

    try:
        with gzip.open(io.BytesIO(data)) as fp:
            return fp.read(limit)
    except (OSError, EOFError, zlib.error) as err:
        raise PagerError(f"{name}: {err}") from None


def fetch(cache, url, timeout):
    """Download an image, or take it from the cache, and return its path."""
    from .cache import digest

    def make(path):
        from .images import probe

        name = url.partition("?")[0].rpartition("/")[2]
        data = download(url, timeout, _MAX_BYTES, name)[0]
        with open(path, "wb") as fp:
            fp.write(data)
        try:
            probe(path)
        except PagerError:
            raise PagerError(f"{name}: not an image") from None

    return cache.file(digest("remote", url), suffix_of(url) or ".img", make)
