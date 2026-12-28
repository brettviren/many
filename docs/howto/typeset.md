# View typeset pages

```sh
pager -T notes.md      # markdown, org, LaTeX, ... to PDF, shown as pages
pager report.pdf       # a PDF directly
```

In the viewer, `V` switches between the typeset and the usual view, and `P` steps
through all pipelines. `+` and `_` change the size of pages.

Make it the default for a type, or choose another engine:

```sh
pager config set pipelines.latex pdf
pager config set typeset.pdf_engine lualatex
pager config set typeset.invert true    # dark pages on a dark terminal
```
