"""pager - a less-like pager with rich rendering.

Importing this package is deliberately cheap.  Sub-modules import their heavy
dependencies (Pygments, markdown-it, Pillow, sqlite3, ...) inside functions.
"""

__version__ = "0.1.0"
