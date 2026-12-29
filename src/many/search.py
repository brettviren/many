"""Searching the text of a view.

A paragraph that was filled over several lines is searched as one text, so
that phrases are found across line breaks.
"""

import re

_MAX_GROUP = 200


def smart_flags(pattern, case):
    if case == "ignore" or (case == "smart" and not any(c.isupper() for c in re.sub(r"\\.", "", pattern))):
        return re.I
    return 0


def _boundary(char, folded):
    """Lookbehind requiring `char` to begin a word, also in camelCase."""
    if not char.isalnum():
        return ""
    if folded and char.isalpha():
        return rf"(?:(?<![^\W_])|(?-i:(?<=[a-z0-9])(?={re.escape(char.upper())})))"
    if char.isupper():
        return r"(?:(?<![^\W_])|(?<=[a-z0-9]))"
    return r"(?<![^\W_])"


def fuzzy_pattern(typed, gap, folded):
    """Regular expression for a fuzzy search.

    Each word typed matches where it occurs exactly, or where its characters
    occur in order inside one word of the text that begins with the first.
    """
    words = []
    for word in typed.split():
        exact = re.escape(word)
        if len(word) < 2:
            words.append(exact)
            continue
        loose = rf"[^\s]{{0,{gap}}}?".join(re.escape(c) for c in word)
        words.append(f"(?:{exact}|{_boundary(word[0], folded)}{loose})")
    return r"[\s\S]{0,60}?".join(words)


class Search:
    """A search term that can be matched against the lines of a view."""

    def __init__(self, typed, case="smart", fuzzy=False, gap=8, direction=1):
        self.typed = typed
        self.fuzzy = fuzzy
        self.direction = direction
        self.error = None
        flags = smart_flags(typed, case)
        if fuzzy:
            self.regex = re.compile(fuzzy_pattern(typed, gap, bool(flags)), flags) if typed.strip() else None
            return
        try:
            self.regex = re.compile(typed, flags)
        except re.error as err:
            self.error = f"not a regular expression ({err}), searching for it literally"
            self.regex = re.compile(re.escape(typed), flags)

    def spans(self, text):
        if self.regex is None:
            return []
        return [m.span() for m in self.regex.finditer(text) if m.end() > m.start()]

    def group(self, view, i):
        """The lines ``(first, last + 1)`` that hold the same paragraph as `i`."""
        first, last, size = i, i + 1, len(view)
        while first and i - first < _MAX_GROUP and view.line(first).cont is not None:
            first -= 1
        while last < size and last - i < _MAX_GROUP and view.line(last).cont is not None:
            last += 1
        return first, last

    def in_group(self, view, first, last):
        """Matches in a paragraph, each a list of ``(line, start, end)``."""
        if last == first + 1:
            return [[(first, a, b)] for a, b in self.spans(view.line(first).text)]
        text, starts = "", []
        for i in range(first, last):
            line = view.line(i)
            if i > first:
                text += line.cont
            starts.append(len(text))
            text += line.text
        out = []
        for a, b in self.spans(text):
            parts = []
            for n, start in enumerate(starts):
                line_end = start + len(view.line(first + n).text)
                lo, hi = max(a, start), min(b, line_end)
                if lo < hi:
                    parts.append((first + n, lo - start, hi - start))
            if parts:
                out.append(parts)
        return out

    def on_line(self, view, i):
        """Matches, as parts, of the paragraph that line `i` belongs to."""
        return self.in_group(view, *(self.group(view, i) if view.is_document else (i, i + 1)))

    def find(self, view, line, column, step):
        """The nearest match strictly after or before a position, or None."""
        size = len(view)
        i = line
        while 0 <= i < size:
            first, last = self.group(view, i) if view.is_document else (i, i + 1)
            matches = self.in_group(view, first, last)
            if step > 0:
                for match in matches:
                    if match[0][:2] > (line, column):
                        return match
                i = last
            else:
                for match in reversed(matches):
                    if match[0][:2] < (line, column):
                        return match
                i = first - 1
        return None
