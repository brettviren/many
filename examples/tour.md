---
title: A tour of the many pager
author: Example
---

# Text

This is **bold**, *italic*, ***both***, ~~struck~~ and `inline code`. A [link](https://example.com), a bare one https://example.org/path and a footnote[^1].
Water is H<sub>2</sub>O and area is m<sup>2</sup>. Press <kbd>q</kbd> to quit. Inline math is $E = mc^2$ and $\alpha_i \le \beta^2$.

[^1]: Footnotes gather at the end.

## Lists

- First item, which is long enough that it has to wrap onto a second line when the terminal is not especially wide, showing the hanging indent.
- Second item
  - Nested item
    1. Numbered
    2. Again
- [x] Finished task
- [ ] Open task

### A third level

> Quoted text can hold *markup* and
> several lines.

> [!WARNING]
> This is an admonition in the style used on GitHub.

> [!NOTE]
> With a `code` word.

## Tables

| Language | Typing  |  Year | Notes                                    |
|:---------|:-------:|------:|:-----------------------------------------|
| Python   | dynamic |  1991 | Batteries **included**                   |
| C++      | static  |  1985 | Many ways to do it                       |
| Rust     | static  |  2015 | The borrow checker has opinions          |

## Code

```python
from dataclasses import dataclass

@dataclass
class Point:
    """A point in the plane."""
    x: float = 0.0
    y: float = 0.0

    def norm(self) -> float:
        return (self.x**2 + self.y**2) ** 0.5  # Euclid
```

```bash
for f in *.md; do echo "viewing $f"; many "$f"; done
```

## Diagrams

```dot
digraph { rankdir=LR; source -> detect -> pipeline -> document -> layout -> screen; pipeline -> pdf -> screen }
```

```plantuml
Alice -> Bob: hello
Bob --> Alice: hi
```

```mermaid
flowchart LR
  A[Edit] --> B{Saved?}
  B -->|yes| C[Refresh]
  B -->|no| A
```

$$
\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}
$$

---

The end.
