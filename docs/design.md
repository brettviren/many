# Design

## Flow

```dot
digraph {
  rankdir=LR; node [shape=box];
  source -> detect -> pipeline;
  pipeline -> Document -> layout -> DocView -> viewer;
  pipeline -> TextView -> viewer;
  viewer -> terminal;
}
```

1. `source.py` reads a file or a stream, only as far as asked. The content of a URL is kept in memory.
2. `detect.py` names the type from the file name, then from the content. For a URL, what the
   server says decides if the name does not, and tells a web page about a file from the file.
3. `pipeline.py` picks a pipeline for the type and runs its stages.
4. The result is a `Document` (`doc.py`) or a `TextView` (`view.py`).
5. `layout.py` turns a `Document` into display lines for the current width.
6. `viewer.py` shows lines, handles keys and searches. `app.py` ties this together
   and also covers `--print`, `-F` and output that is not a terminal.

## Pipelines and stages

A stage is a function registered with `@stage(name, needs=[programs], slow=bool)`.
The first stage gets the `Source`. Stages in between pass the path of an intermediate
file. The last returns a `Document` or a `TextView`. `PIPELINES` lists, for each file
type, named sequences of stages. The first that has its programs is the default, unless
the configuration or command line names another. Users can add command stages and
pipelines in the configuration.

To add a renderer, write a stage and add a pipeline that uses it. Competing
pipelines can be compared in the viewer with `P`.

## Content

- **Document**: blocks holding runs of text. Runs have *roles* such as "bold", not
  colors. The markdown, org and pandoc parsers all produce it.
- **TextView**: text, terminal output and code. Lines are styled when painted, so a
  large file or an endless stream opens at once.
- **Line**: one row, or more for scaled text and images. `prefix` is decoration that
  search ignores. `cont` marks a line that continues a filled paragraph, which lets
  search find phrases across line breaks.

## Highlighting and themes

Engines (Pygments, Emacs, external commands) turn code into tokens with names like
"string.escape". Themes map tokens and document elements to styles, by variant and
by language. Tokens do not depend on the theme, so they are cached.

## Work in the background

The main thread owns the terminal. Slow pipelines, diagrams, image conversion and
highlighting of large files run in a thread pool. Results wake the main loop, which
lays out again while keeping the position. An image is loaded when first visible.

## Terminal

At start `term.py` asks for the colors, cell size and supported protocols in one
round trip, and other work goes on until the answer arrives. A frame is compared with
the one before, and only rows and image placements that differ are sent.

The mouse is reported to us except with Shift held. A selection is two characters of
the view, by line and offset, where negative offsets are in the prefix. Where it begins
decides what it may cover: `DocView.region` gives a source block, a section such as a quote,
or no limit. `CodePlace` ties each line of a source block to its row of source, so that
copied code comes from the source and not from the screen. Buttons are in the `suffix` of
a line, which is never part of a selection. They exist only while `Context.mouse` is set.
`link_footnotes` in `doc.py` ties footnotes to their markers for all parsers.

## Cache

`cache.py` keeps small results in sqlite3 and images and PDFs as files, both under a
hash of the content and all parameters. Old entries are removed when it grows too large.

## Emacs

`emacs.py` starts a daemon with `emacs -Q` and our `elisp/many-init.el`. Its socket is
in the user's private runtime directory and its name holds a hash of the elisp, so a new
version gets a new daemon. It reads none of the user's Emacs files.

## Untrusted content

Files are only data. Control characters are shown, not sent. Remote images are
fetched only when the user presses `D`. Relative links and images of a document from a URL
resolve against that URL (`Context.base`), never to local files. Org source blocks and evaluating macros are not run. LaTeX runs without shell
escape and without a project's `latexmkrc`. PlantUML runs in its sandbox profile.

## Startup time

Modules import heavy dependencies inside functions. Check with
`python -X importtime -m many --print FILE`.

## Documentation

The pages in `docs/` are markdown. `scripts/docs.py` makes the HTML beside them with pandoc, and
`uv build` runs it. The order of pages is that of the links in each `index.md`, and a link that
leads nowhere is an error. `scripts/screenshots.py` takes the pictures again, in kitty on a
virtual X server. The picture in `index.md` shows that page, so it is taken several times over.
