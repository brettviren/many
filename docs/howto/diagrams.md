# View diagrams

Code blocks in `dot`, `mermaid` and `plantuml`, and display math, are shown as images.
Files such as `graph.dot` are too.

- `t` cycles all diagrams between image, code and both.
- `T` does so for the first diagram on the screen.

Each needs its program: `dot`, `mmdc`, `plantuml` or LaTeX. If yours has another name
or needs options, set the command:

```sh
pager config set diagram.mermaid '["npx", "mmdc"]'
```
