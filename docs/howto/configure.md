# Configure

Everything has a default. Settings are read from `~/.config/pager/config.toml` and then
`~/.config/pager/<hostname>.toml`.

```sh
pager config explain            # describe all options
pager config list --changed     # what you have set, and where
pager config set theme.name gruvbox
pager config set --host document.max_width 120
pager config check              # find mistakes and missing programs
pager --set theme.variant=light file.md   # for one run
```

## Keys

```toml
[keys]
"C-c C-c" = "quit"
"x" = "next-file"
"p" = ""            # unbind
```

`pager config keys` lists the commands.

## Themes

`pager config themes` lists them, and `M-t` tries them in turn. Your own go in
`~/.config/pager/themes/NAME.toml`:

```toml
inherit = "default"

[dark.palette]
blue = "#88aaff"

[dark.document]
h1 = "bold orange"

[dark.code.python]
decorator = "italic teal"
```

## Pipelines

`pager info FILE` shows the detected type and its pipelines. Add your own from commands:

```toml
[types]
"*.adoc" = "asciidoc"

[stages.adoc-html]
command = ["asciidoctor", "-o", "{out}", "{in}"]
output = "html"

[custom_pipelines.adoc]
input = "asciidoc"
stages = ["adoc-html", "pandoc"]

[pipelines]
asciidoc = "adoc"
```

## Org attachments

Links such as `[[attachment:plot.png]]` show as images. The folder is found as Emacs does, from
the `ID` or `DIR` property of the entry or one above it. If you changed `org-attach-id-dir`
(formerly `org-attach-directory`), tell pager:

```sh
pager config set org.attach_dir ~/org/attach
```
