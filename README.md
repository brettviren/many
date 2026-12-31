![Logo of many](docs/logo.svg)

# many

*Even if less is more than most, sometimes you want many.*

`many` is a terminal pager in the manner of `less` that renders documents, source code,
images and diagrams. It looks best in [kitty](https://sw.kovidgoyal.net/kitty/), where it
uses the graphics and text sizing protocols, and works in other terminals with plainer
output.

```sh
many README.md            # rendered markdown; org, code, PDF, images ... too
many -T paper.org         # typeset to PDF and show the pages
many --watch notes.md     # refresh as the file is saved
many https://example.com/ # a web page, or a URL of any other format
git log -p | many         # stands in for less
```

Press `h` for the key bindings, which follow `less` and Emacs.

![A markdown file shown by many](docs/screenshots/markdown.png)

## Install

With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/brettviren/many
```

This needs Python 3.11 or newer. Other programs add features when present:
`pandoc`, LaTeX, `rsvg-convert`, `pdftoppm`, `dot`, `mmdr`, `plantuml` and `emacs`.
`many config check` lists which were found.

The manual page is installed too, but `uv` leaves it where `man` does not look. To use `man many`:

```sh
mkdir -p ~/.local/share/man/man1
ln -s "$(uv tool dir)/many/share/man/man1/many.1" ~/.local/share/man/man1/
```

To have `man`, `git` and other programs use it, set `PAGER=many`.

## Features

- **Mostly a drop-in replacement for `less`**: its keys and common options, `LESS`, and
  input from a pipe, of any length.
- **Format detection** from file name and content, which also works with standard input.
- **URLs** in place of files, for web pages and all other formats.
- **Fast and beautiful rendering**, with scaled headings, tables, images and math.
  Images on the web are fetched only when you ask.
- **Diagrams** in `dot`, `mermaid` and `plantuml` are drawn in place of their code.
- **Typesetting**: view markdown, org, LaTeX and others as PDF pages, and switch between
  that, the rendered text and the source.
- **Selection** that knows the content. Drag inside code or a quote to get only its text, or
  drag from elsewhere to get all that is shown. Buttons copy code, tables (CSV or source),
  images and diagrams (source, org, PNG or SVG).
- **Search** by regular expression, or fuzzy as you type.
- **Watching**: refresh when the file is saved and keep your place, or follow a growing log.
- **Navigation** by heading, mark, page and line, and links between footnotes and their markers.
- **Highlighting** by Pygments, Emacs or a command of your choice.
- **Configurable** keys, themes for dark and light terminals, and rendering pipelines.

### Supported formats

| Kind | Formats |
|---|---|
| Markup | markdown, Emacs org, reStructuredText, HTML, LaTeX, Typst, man pages (roff) |
| Documents | PDF, PostScript, EPUB, DOCX, ODT, Jupyter notebooks |
| Images | PNG, JPEG, GIF, WebP, AVIF, TIFF, BMP, ICO, PPM, SVG |
| Diagrams | GraphViz dot, mermaid, PlantUML |
| Text | source code in the hundreds of languages that Pygments knows, plain text, output with ANSI colors |
| Other | binary data, as a hex dump |

LaTeX and Typst show as highlighted source unless you ask for pages with `-T`. Images, pages
and drawn diagrams need a terminal with the kitty graphics protocol. Some formats need a helper
program, which `many config check` lists. Files packed with gzip, bzip2 or xz are read directly.

## More

- [Home page](docs/index.md)
- [How-to guides](docs/howto/index.md)
- [Design](docs/design.md)

## License

Copyright (C) 2026 Brett Viren. This is free software under the GNU General Public
License, version 3 or any later version. See [LICENSE](LICENSE).
