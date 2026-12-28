# Use with the shell and other programs

## Completion

```sh
pager completions fish > ~/.config/fish/completions/pager.fish
pager completions bash > ~/.local/share/bash-completion/completions/pager
pager completions zsh  > ~/.zfunc/_pager
```

## In place of less

```sh
export PAGER=pager
git config --global core.pager pager
```

The common `less` options work, and so do `F`, `X`, `S`, `N`, `i` and `s` in the `LESS`
variable. When output is not a terminal, content passes through unchanged. Use `--print`
to get rendered text:

```sh
pager --print --color=always --width 80 notes.md
```

`NO_COLOR=1` or `--no-color` turns color off.
