"""pager - a less-like pager with rich rendering.

Copyright (C) 2026 Brett Viren.  SPDX-License-Identifier: GPL-3.0-or-later

Importing this package is deliberately cheap.  Sub-modules import their heavy
dependencies (Pygments, markdown-it, Pillow, sqlite3, ...) inside functions.
"""

__version__ = "0.1.0"
