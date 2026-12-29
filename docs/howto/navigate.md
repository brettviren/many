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

## Mouse

![A table and source code with their buttons](../screenshots/code.png)

- Click **⧉ copy** at the top of a source block, quote or note to select and copy all of it.
  The title of a note is left out.
- Click **⧉ csv** above a table to copy its cells as comma-separated values, with quotes where
  needed. **⧉ src** copies the table's lines from the markdown or org file. For org these include
  column widths and alignments, `#+name`, `#+caption`, `#+attr_...` and `#+TBLFM` lines.
  Other formats and pipelines, such as those using pandoc, have no `src`.
- Click **⧉ png**, **⧉ jpg** and such above an image to copy the data of its file.
- Diagrams have a button named by their language, such as **⧉ dot**, that copies the source.
  **⧉ org** copies it as an org source block. In an org file that is the original block with its
  header arguments, `#+name` and such. **⧉ png** and **⧉ svg** copy the drawing. These have the colors that the diagram program
  chooses, on white, and not those of the terminal. Display math has the same with **⧉ latex**.
- Click a footnote marker to go to the footnote, and `↩` there to go back to a marker. `''` also
  returns to where you were.
- Drag inside a source block to select part of it. The selection stays within the block
  and holds only the source: no padding, frame, line numbers or breaks of wrapped lines.
  Drag past the top or bottom of the screen to scroll. In code and text files the whole file is the block.
- Drag from a quote, note, verse or other special section to select within it in the same
  way. Bars are left out and wrapped lines are joined.
- Drag from anywhere else to select all that is shown, across blocks and with their formatting.
- Hold `Shift` to make the terminal's own selection, from any place. In kitty,
  `C-S-M` and drag selects a rectangle, and `S`-click opens a link.
- The wheel scrolls.

Text is copied when the button is released, to both the X11 primary selection and the
clipboard. To choose one, set `mouse.copy_to` to `primary` or `clipboard`. The terminal must
accept OSC 52, as kitty does; this also works over SSH. xterm needs `allowWindowOps`.
Images need a terminal with
[OSC 5522](https://sw.kovidgoyal.net/kitty/clipboard/), such as kitty 0.44.1 or newer. Elsewhere
their buttons are not shown.
`mouse.enabled = false` leaves the mouse to the terminal, and removes the buttons.

## Search

- `/` or `?` then a regular expression and `RET`, as in `less`.
- `C-s` or `C-r` searches as you type and is *fuzzy*: `cfgld` finds `config_load`.
  Repeat the key for the next match. `ESC` ends the search, `C-g` returns to where it began.
- After either kind, `n` and `N` step through the same matches.

Lower case text ignores case. `-i` changes that, and `M-u` hides the highlighting.

![A fuzzy search in Python source with C-s](../screenshots/search.png)
