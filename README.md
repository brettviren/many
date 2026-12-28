# pager

A pager in the manner of `less` that renders documents, source code, images and
diagrams in the terminal. It looks best in [kitty](https://sw.kovidgoyal.net/kitty/),
where it uses the graphics and text sizing protocols, and works in other terminals
with plainer output.

```sh
pager README.md            # rendered markdown; org, code, PDF, images ... too
pager -T paper.org         # typeset to PDF and show the pages
pager --watch notes.md     # refresh as the file is saved
git log -p | pager         # stands in for less
```

Press `h` for the key bindings, which follow `less` and Emacs.

## Install

With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/brettviren/pager
```

This needs Python 3.11 or newer. Other programs add features when present:
`pandoc`, LaTeX, `rsvg-convert`, `pdftoppm`, `dot`, `mmdr`, `plantuml` and `emacs`.
`pager config check` lists which were found.

Debian has a `pager` command of its own that usually runs `less`. Whichever comes
first in your `PATH` is used, also by programs such as `man` that run `pager`.

## More

- [How-to guides](docs/howto/)
- [Design](docs/design.md)

## License

Copyright (C) 2026 Brett Viren. This is free software under the GNU General Public
License, version 3 or any later version. See [LICENSE](LICENSE).
