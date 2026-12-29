# View diagrams

Code blocks in `dot`, `mermaid` and `plantuml`, and display math, are shown as images.
Files such as `graph.dot` are too.

![Diagrams in three languages, drawn by many](../screenshots/diagrams.png)

- `t` cycles all diagrams between image, code and both.
- `T` does so for the first diagram on the screen.

Buttons above a diagram copy its source, or the drawing as PNG or SVG. See [Mouse](navigate.md#mouse).

Each needs its program: `dot`, `mmdr`, `plantuml` or LaTeX. If yours has another name
or needs options, set the command:

```sh
many config set diagram.plantuml '["java", "-jar", "/opt/plantuml.jar"]'
```

## Mermaid

[`mmdr`](https://github.com/1jehuang/mermaid-rs-renderer) is written in Rust and needs no
JavaScript or browser:

```sh
cargo install mermaid-rs-renderer
```

The original `mmdc` also works, if you set `diagram.mermaid` to `["mmdc"]`.
