# Choose a syntax highlighter

Pygments, inside the program, is the default. Emacs and external commands also work.

![Python source with line numbers](../screenshots/source.png)

```sh
many --highlighter emacs init.el
many config set highlight.engine bat
many config set highlight.languages.org emacs    # for one language
```

Any command that writes ANSI colors can be added:

```toml
[highlight.commands]
chroma = ["chroma", "--lexer={lang}", "--formatter=terminal16m"]
```

The first use of Emacs starts a daemon, private to `many`, that later runs share.
It exits after an hour without use, or with `many emacs stop`.
