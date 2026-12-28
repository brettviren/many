# Move and search

Keys are those of `less`, plus Emacs equivalents. Press `h` for all of them.

| Keys | Action |
|---|---|
| `SPC` `b`, `d` `u`, `j` `k` | window, half window, line |
| `g` `G`, `50%`, `120g` | start, end, percent, line |
| `]` `[` | next and previous heading |
| `m` *x*, `'` *x* | set a mark, go to it |
| `:n` `:p` | next and previous file |

The status bar shows the line and the number of lines, or pages for content such as PDF.
A number before `g` counts the same way, so `5g` goes to page 5 of a PDF.
A `+` after the total means that there is more to read: from a pipe, or in a file over 64 MB.
`G` reads all of it.

## Remote images

Images on the web show as links until you press `D`, which downloads them. Links to
images count too. An image is known by the extension of its URL, such as `.png`.

## Search

- `/` or `?` then a regular expression and `RET`, as in `less`.
- `C-s` or `C-r` searches as you type and is *fuzzy*: `cfgld` finds `config_load`.
  Repeat the key for the next match. `ESC` ends the search, `C-g` returns to where it began.
- After either kind, `n` and `N` step through the same matches.

Lower case text ignores case. `-i` changes that, and `M-u` hides the highlighting.
