# View typeset pages

```sh
many -T notes.md      # markdown, org, LaTeX, ... to PDF, shown as pages
many report.pdf       # a PDF directly
```

![A markdown file as typeset pages](../screenshots/typeset.png)

In the viewer, `V` switches between the typeset and the usual view, and `P` steps
through all pipelines. `+` and `_` change the size of pages.

Make it the default for a type, or choose another engine:

```sh
many config set pipelines.latex pdf
many config set typeset.pdf_engine lualatex
many config set typeset.invert true    # dark pages on a dark terminal
```
