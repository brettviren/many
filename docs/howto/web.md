# View a URL

```sh
many https://example.com/                          # web pages
many https://example.com/notes.org                 # any format that a file can have
many -T https://example.com/paper.md               # typeset it
many https://example.com/a.py b.py                 # mix URLs and files
```

URLs begin with `http://`, `https://` or `file://`. The last is the same as naming the file.

The format comes from the `Content-Type` that the server sends, the name in the URL and the
content. `many info URL` tells which it is and why. Use `-t TYPE` if it is wrong.

Links go to where they would in a browser. Images of the page are fetched when you press `D`.
`R` downloads the page again. Watching and editing need a file.

The content stays in memory. Only when a helper program needs a file, as for PDF, images and
typesetting, is it written to the [cache](configure.md). Relative images are missing from
typeset pages.

`many` gives up on a server that is silent for `url.timeout` seconds, 20 by default.
