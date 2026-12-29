# Use with the shell and other programs

## Completion

```sh
many completions fish > ~/.config/fish/completions/many.fish
many completions bash > ~/.local/share/bash-completion/completions/many
many completions zsh  > ~/.zfunc/_many
```

## In place of less

```sh
export PAGER=many
git config --global core.pager many
```

The common `less` options work, and so do `F`, `X`, `S`, `N`, `i` and `s` in the `LESS`
variable. When output is not a terminal, content passes through unchanged. Use `--print`
to get rendered text:

```sh
many --print --color=always --width 80 notes.md
```

`NO_COLOR=1` or `--no-color` turns color off.
