# Choose a syntax highlighter

Pygments, inside the program, is the default. Emacs and external commands also work.

```sh
pager --highlighter emacs init.el
pager config set highlight.engine bat
pager config set highlight.languages.org emacs    # for one language
```

Any command that writes ANSI colors can be added:

```toml
[highlight.commands]
chroma = ["chroma", "--lexer={lang}", "--formatter=terminal16m"]
```

The first use of Emacs starts a daemon, private to `pager`, that later runs share.
It exits after an hour without use, or with `pager emacs stop`.
