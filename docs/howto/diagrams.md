# View diagrams

Code blocks in `dot`, `mermaid` and `plantuml`, and display math, are shown as images.
Files such as `graph.dot` are too.

- `t` cycles all diagrams between image, code and both.
- `T` does so for the first diagram on the screen.

Each needs its program: `dot`, `mmdr`, `plantuml` or LaTeX. If yours has another name
or needs options, set the command:

```sh
pager config set diagram.plantuml '["java", "-jar", "/opt/plantuml.jar"]'
```

## Mermaid

[`mmdr`](https://github.com/1jehuang/mermaid-rs-renderer) is written in Rust and needs no
JavaScript or browser:

```sh
cargo install mermaid-rs-renderer
```

The original `mmdc` also works, if you set `diagram.mermaid` to `["mmdc"]`.
