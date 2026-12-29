# Configure

Everything has a default. Settings are read from `~/.config/many/config.toml` and then
`~/.config/many/<hostname>.toml`.

```sh
many config explain            # describe all options
many config list --changed     # what you have set, and where
many config set theme.name gruvbox
many config set --host document.max_width 120
many config check              # find mistakes and missing programs
many --set theme.variant=light file.md   # for one run
```

## Keys

```toml
[keys]
"C-c C-c" = "quit"
"x" = "next-file"
"p" = ""            # unbind
```

`many config keys` lists the commands.

## Themes

`many config themes` lists them, and `M-t` tries them in turn. This is `gruvbox` in a light terminal:

![An org file in the light gruvbox theme](../screenshots/light.png)

Your own go in
`~/.config/many/themes/NAME.toml`:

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

`many info FILE` shows the detected type and its pipelines. Add your own from commands:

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
(formerly `org-attach-directory`), tell `many`:

```sh
many config set org.attach_dir ~/org/attach
```
