"""The interactive viewer."""

import os
import select
import signal
import time
from bisect import bisect_right
from collections import deque

from . import term as T
from .doc import NOTE, NOTE_REF
from .errors import PagerError
from .keys import COMMANDS, Keymap
from .lines import Line, Span, fill_end, highlight_spans, spans_width, split_rows
from .search import Search
from .style import PLAIN
from .width import clean, cut, fit, text_width

COVERED = None  # screen row that is part of a taller item above it


class Quit(Exception):
    pass


class FileState:
    """One of the files being viewed."""

    def __init__(self, source, filetype):
        self.source = source
        self.filetype = filetype
        self.pipeline = None  # name of the pipeline in use
        self.wanted = None  # pipeline asked for by the user
        self.content = None  # Document or TextView
        self.view = None
        self.modes = {}  # diagram modes of single blocks
        self.top = 0
        self.sub = 0
        self.marks = {}
        self.error = None
        self.busy = None
        self.laid = 0  # Viewer.settings when the view was laid out


class Frame:
    """The desired content of the screen."""

    def __init__(self, rows):
        self.rows = [""] * rows
        self.images = {}  # (image id, place) to (row, col, cols, crop)


class Selection:
    """Text chosen with the mouse, between two characters of a view.

    Each is a tuple of its line, where it starts and where it ends.  A `free`
    selection holds all that is on the screen, others leave out decoration.
    """

    def __init__(self, anchor, pointer, free=False):
        self.anchor = anchor
        self.free = free
        self.head = None  # until the pointer moves
        self.pointer = pointer  # screen (column, row)
        self.pressed = pointer[1]  # screen row
        self.active = True  # the button is down

    def bounds(self):
        """The ``(line, character)`` positions of the start and the end."""
        low, high = sorted((self.anchor, self.head))
        return low[:2], (high[0], high[2])


class Viewer:
    def __init__(self, terminal, ctx, files, make_content, watch=False):
        self.term = terminal
        self.ctx = ctx
        self.cfg = ctx.cfg
        self.files = files
        self.at = 0
        self.settings = 0  # counts changes that call for a new layout
        self.make_content = make_content
        self.mode = "none"
        self.keymap = Keymap(self.cfg.table("keys"))
        self.watch = watch
        self.follow = False
        self.wrap = self.cfg["wrap"]
        self.numbers = self.cfg["line_numbers"]
        self.case = self.cfg["search.case"]
        self.diagram_mode = self.cfg["diagram.show"]
        self.left = 0
        self.search = None
        self.current = None  # the match last moved to, as parts
        self.show_matches = True
        self.selection = None
        self.message = None
        self.message_error = False
        self.keys = deque()
        self.sequence = ()
        self.number = ""
        self.prompt = None
        self.history = None
        self.help_from = None
        self.shown = None
        self.placed = {}  # images that the terminal shows, as in Frame.images
        self.sent = {}  # image key to (id, height) or None while loading
        self.failed = {}
        self.downloads = set()  # URLs of images on their way
        self.download_errors = []
        self.next_id = (os.getpid() % 30000) * 1000 + 1
        self.row_cache = {}
        self.done = deque()
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_w, False)
        os.set_blocking(self.wake_r, False)
        self.pool = None
        self.last_check = 0
        self.changed_at = None
        self.alternate = self.cfg["alternate_screen"]
        self.resized = False
        self.active = False
        ctx.submit = self.submit

    # Background work

    def submit(self, work, label="", then=None):
        """Run `work` in a thread, then `then` or its callable result here."""
        if self.pool is None:
            from concurrent.futures import ThreadPoolExecutor

            self.pool = ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2) + 1))

        def run():
            result = error = None
            try:
                result = work()
            except PagerError as err:
                error = str(err)
            except Exception as err:  # a bug or a surprising file must not hang the view
                error = f"{type(err).__name__}: {err}"
            self.done.append((label, result, error, then))
            try:
                os.write(self.wake_w, b"x")
            except OSError:
                pass

        self.pool.submit(run)

    def finish_work(self):
        """Handle results of background work, returning whether any arrived."""
        try:
            os.read(self.wake_r, 4096)
        except BlockingIOError:
            pass
        relayout = False
        count = len(self.done)
        while self.done:
            label, result, error, then = self.done.popleft()
            if then:
                then(result, error)
            elif error:
                self.say(error, True)
            elif label == "diagram":
                relayout = True
            elif callable(result):
                result()
                self.row_cache.clear()
        if relayout:
            self.relayout()
        return count > 0

    # Screen

    def size_changed(self):
        cols, rows, cell = T.window_size(self.term.fd_out)
        old = (self.ctx.cols, self.ctx.rows, self.ctx.caps.cell)
        if cell:
            self.ctx.caps.cell = cell
        self.ctx.cols, self.ctx.rows = cols, rows
        self.shown = None
        self.row_cache.clear()
        return old != (cols, rows, self.ctx.caps.cell)

    def enter(self):
        self.term.raw()
        start = "\x1b[?1049h" if self.alternate else "\n" * (self.ctx.rows - 1)
        # Bracketed: hide cursor, no autowrap, unambiguous key codes.
        self.term.write(start + "\x1b[?25l\x1b[?7l\x1b[>1u" + (T.MOUSE_ON if self.ctx.mouse else ""))
        self.shown = None
        self.active = True

    def leave(self):
        if not self.active:
            return
        self.active = False
        out = (T.MOUSE_OFF if self.ctx.mouse else "") + "\x1b[<u\x1b[?7h\x1b[?25h"
        if self.alternate:
            out = self.forget_images() + out + "\x1b[?1049l"
        else:
            out += f"\x1b[{self.ctx.rows};1H\x1b[K"
        self.term.write(out)
        self.term.cooked()

    def forget_images(self):
        """Codes that remove all images, which are then sent again when needed."""
        out = "".join(T.remove_image(s[0]) for s in self.sent.values() if s)
        self.sent = {key: None for key, s in self.sent.items() if s is None}
        self.placed = {}
        return out

    @property
    def file(self):
        return self.files[self.at]

    @property
    def view(self):
        return self.file.view

    @property
    def page(self):
        """Rows available to content."""
        return max(1, self.ctx.rows - 1)

    def gutter(self):
        if not self.numbers or self.view.is_document:
            return 0
        return max(4, len(str(len(self.view)))) + 2

    def text_width(self):
        return max(1, self.ctx.cols - self.gutter())

    def rows_of(self, i):
        """Rows of a wrapped text line, as lists of spans."""
        rows = self.row_cache.get(i)
        if rows is None:
            if len(self.row_cache) > 2000:
                self.row_cache.clear()
            rows = self.row_cache[i] = split_rows(self.view.line(i).spans, self.text_width())
        return rows

    def height(self, i):
        line = self.view.line(i)
        if line.wrap:
            return len(self.rows_of(i)) if self.wrap else 1
        return line.height

    def draw(self):
        """Bring the screen up to date."""
        frame = self.compose()
        frame.rows.append(self.status_row())
        out = []
        old = self.shown
        size = len(frame.rows)
        if old is None:
            changed = [True] * size
            # Clearing by line leaves images alone, so place them all again.
            out += [T.remove_place(*key) for key in self.placed]
            self.placed = {}
        else:
            changed = [a != b for a, b in zip(frame.rows, old.rows, strict=True)]
            for order in (range(1, size), range(size - 1, 0, -1), range(1, size)):
                for r in order:
                    # Tall items are redrawn as a whole.
                    if (frame.rows[r] is COVERED or old.rows[r] is COVERED) and (changed[r] or changed[r - 1]):
                        changed[r] = changed[r - 1] = True
        for r in range(size):
            if changed[r]:
                out.append(f"\x1b[{r + 1};1H\x1b[K")
        for r in range(size):
            if changed[r] and frame.rows[r]:
                out.append(f"\x1b[{r + 1};1H{frame.rows[r]}")
        for key in self.placed.keys() - frame.images.keys():
            out.append(T.remove_place(*key))
        for key, place in frame.images.items():
            if self.placed.get(key) != place:
                row, col, cols, crop = place
                out.append(f"\x1b[{row + 1};{col + 1}H" + T.place_image(*key, cols, crop))
        self.shown, self.placed = frame, frame.images
        cursor = "\x1b[?25l"
        if self.prompt:
            cursor = f"\x1b[{size};{self.prompt.column() + 1}H\x1b[?25h"
        self.term.write("\x1b[?2026h" + "".join(out) + cursor + "\x1b[?2026l")

    def compose(self):
        frame = Frame(self.page)
        view, page = self.view, self.page
        row, i, sub = 0, self.file.top, self.file.sub
        size = len(view)
        while row < page and i < size:
            line = view.line(i)
            total = self.height(i)
            count = min(total - sub, page - row)
            if line.image is not None:
                self.compose_image(frame, row, line, i, sub, count)
            elif line.scale:
                self.compose_scaled(frame, row, line, i, sub, count, total)
            elif line.wrap:
                self.compose_text(frame, row, line, i, sub, count)
            else:
                frame.rows[row] = self.encode_line(line, i)
            row += count
            sub = 0
            i += 1
        for r in range(row, page):
            if view.is_document or not view.complete:
                break
            frame.rows[r] = T.encode([Span("~", self.ctx.theme.document("linenum"))], self.mode)
        return frame

    def match_ranges(self, i):
        """Highlighted character ranges ``(start, end, style)`` of a line."""
        if not self.search or not self.show_matches:
            return []
        style = self.ctx.theme.document("search")
        here = self.ctx.theme.document("search.current")
        if self.mode == "none":
            style = here = PLAIN._replace(attrs=16)
        out = []
        for match in self.search.on_line(self.view, i):
            now = match == self.current
            out += [(a, b, here if now else style) for n, a, b in match if n == i]
        return out

    def selected_range(self, i):
        """The selected character range of a line, as `match_ranges` has it."""
        if self.selection is None or self.selection.head is None:
            return []
        low, high = self.selection.bounds()
        if not low[0] <= i <= high[0]:
            return []
        style = self.ctx.theme.document("selection") if self.mode != "none" else PLAIN._replace(attrs=16)
        first = self.view.first(i, self.selection.free)
        size = len(self.view.line(i).shown)
        return [(low[1] if i == low[0] else first, high[1] if i == high[0] else size, style)]

    def prefix(self, line, i):
        """The prefix of a line, showing the selected part."""
        size = sum(len(s.text) for s in line.prefix)
        return highlight_spans(line.prefix, [(a + size, b + size, s) for a, b, s in self.selected_range(i)])

    def encode_line(self, line, i, scale=None):
        spans = highlight_spans(line.spans, self.match_ranges(i)) if line.spans else []
        spans = highlight_spans(spans, self.selected_range(i))
        spans = self.clip([*self.prefix(line, i), *spans, *line.suffix], self.ctx.cols, scale)
        text = T.encode(spans, self.mode, scale)
        if line.fill is not None and line.width:
            pad = min(self.ctx.cols, fill_end(line)) - T.cells(spans)
            if pad > 0:
                text += T.encode([Span(" " * pad, line.fill)], self.mode)
        return text

    def clip(self, spans, width, scale=None):
        """Keep spans within the screen, as the terminal does not wrap."""
        if scale or spans_width(spans) <= width:
            return spans
        out = []
        for text, style in spans:
            head, rest = cut(text, width)
            out.append(Span(head, style))
            width -= text_width(head)
            if rest:
                break
        return out

    def compose_scaled(self, frame, row, line, i, sub, count, total):
        if count == total:
            prefix = T.encode(self.prefix(line, i), self.mode)
            body = Line(line.spans)
            frame.rows[row] = prefix + self.encode_line(body, i, line.scale)
            for r in range(row + 1, row + count):
                frame.rows[r] = COVERED
        else:
            # Tall text can not be shown in part.  Use the row nearest its middle.
            frame.rows[row + count - 1 if sub else row] = self.encode_line(line, i)

    def compose_text(self, frame, row, line, i, sub, count):
        gutter = self.gutter()
        if self.wrap:
            rows = self.rows_of(i)[sub : sub + count]
            start = sum(len(s.text) for r in self.rows_of(i)[:sub] for s in r)
        else:
            rows, start = [line.spans], 0
        overlays = [r for r in (self.match_ranges(i), self.selected_range(i)) if r]
        for n, spans in enumerate(rows):
            length = sum(len(s.text) for s in spans)
            for ranges in overlays:
                here = [(a - start, b - start, s) for a, b, s in ranges if b > start and a < start + length]
                spans = highlight_spans(spans, [(max(0, a), b, s) for a, b, s in here])
            start += length
            if not self.wrap:
                spans = self.chop(spans)
            if gutter:
                label = str(i + 1) if n + sub == 0 else ""
                spans = [Span(f"{label:>{gutter - 2}}  ", self.ctx.theme.document("linenum")), *spans]
            frame.rows[row + n] = T.encode(spans, self.mode)

    def chop(self, spans):
        """The part of a long line selected by horizontal scrolling."""
        out, skip, room = [], self.left, self.text_width()
        over = spans_width(spans) - skip > room
        room -= over
        for text, style in spans:
            if skip:
                head, text = cut(text, skip)
                skip -= text_width(head)
                if not text:
                    continue
                skip = 0
            head, rest = cut(text, room)
            out.append(Span(head, style))
            room -= text_width(head)
            if rest or room <= 0:
                break
        if over:
            out.append(Span(">", self.ctx.theme.document("status")))
        return out

    def compose_image(self, frame, row, line, i, sub, count):
        image = line.image
        prefix = T.encode(self.prefix(line, i), self.mode)
        for r in range(row, row + count):
            frame.rows[r] = prefix
        col = T.cells(line.prefix)
        sent = self.sent.get(image.key)
        if sent:
            ident, pixels, wide = sent
            crop = None
            if count < image.rows:
                # Rows of the source image per row of cells.
                step = wide / (image.cols * self.ctx.cell[0]) * self.ctx.cell[1]
                top = round(sub * step)
                crop = (top, max(1, min(round(count * step), pixels - top)))
                if top >= pixels:
                    return
            frame.images[ident, i + 1] = (row, col, image.cols, crop)
            return
        error = self.failed.get(image.key)
        if error is None and image.key not in self.sent:
            self.load_image(image)
        text = f" {error or 'loading'}: {image.label} " if error else f" {image.label} … "
        style = self.ctx.theme.document("error" if error else "placeholder")
        frame.rows[row + count // 2] = prefix + T.encode(
            [Span(fit(clean(text), self.ctx.cols - col), style)], self.mode
        )

    def load_image(self, image):
        from .images import probe

        self.sent[image.key] = None

        def work():
            path = image.load()
            w, h, _ = probe(path)
            return path, w, h

        def then(result, error):
            if error:
                self.failed[image.key] = error
                self.sent.pop(image.key, None)
                return
            path, w, h = result
            ident = self.next_id
            self.next_id += 1
            try:
                self.term.write(T.transmit_image(ident, path, self.ctx.caps.file_transfer))
            except OSError as err:
                self.failed[image.key] = str(err)
                return
            self.sent[image.key] = (ident, h, w)

        self.submit(work, "image", then)

    # Status line

    def status_row(self):
        theme = self.ctx.theme.document
        cols = self.ctx.cols
        if self.prompt:
            return T.encode(self.prompt.spans(theme, cols), self.mode)
        base = theme("status")
        name = theme("status.name")
        if self.mode == "none":
            base = name = PLAIN._replace(attrs=16)
        left = []
        if self.message:
            style = theme("status.error" if self.message_error else "status.message")
            left.append(
                Span(" " + clean(self.message.replace("\n", " ")) + " ", style if self.mode != "none" else base)
            )
        elif self.sequence or self.number:
            left.append(Span(f" {self.number}{' '.join(self.sequence)}", name))
        elif self.cfg["status"] == "minimal":
            left.append(Span(" " + ("(END)" if self.at_end() else ":"), name))
        else:
            title = "Help: press q to return" if self.help_from is not None else self.file.source.title
            if len(self.files) > 1 and self.help_from is None:
                title += f" ({self.at + 1}/{len(self.files)})"
            left.append(Span(f" {clean(title)} ", name))
            heading = self.view.heading_at(self.file.top) if self.view.is_document else None
            if heading:
                left.append(Span(f" {clean(heading)}", base))
        right = []
        if self.file.busy:
            right.append(self.file.busy)
        if self.downloads:
            right.append(f"downloading {len(self.downloads)}…")
        if self.watch or self.follow:
            right.append("follow" if self.follow else "watch")
        if self.cfg["status"] == "full" and self.help_from is None and self.file.pipeline:
            kind = self.file.filetype
            what = kind.key
            right.append(f"{what}:{self.file.pipeline}" if self.file.pipeline != what else what)
        right.append(self.position())
        # A message matters more than what is always there.
        while self.message and right and spans_width(left) + text_width("  ".join(right)) + 2 > cols:
            right.pop(0)
        tail = "  ".join(right) + " "
        room = cols - text_width(tail) - 1
        used = spans_width(left)
        if used > room:
            left = self.clip(left, max(0, room))
            used = spans_width(left)
        return T.encode([*left, Span(" " * max(0, cols - used - text_width(tail)) + tail, base)], self.mode)

    def place(self):
        """Current line, or page of paged content, and how many there are."""
        size = len(self.view)
        if self.view.is_document and self.view.pages:
            return self.page_shown() + 1, len(self.view.pages)
        return min(self.file.top + 1, size), size

    def page_shown(self):
        """Index of the page of paged content that fills most of the screen."""
        view = self.view
        top = view.rows_before(self.file.top) + self.file.sub
        starts = [view.rows_before(i) for i in view.pages] + [view.rows_before(len(view))]
        best = most = 0
        for n in range(max(0, bisect_right(starts, top) - 1), len(view.pages)):
            if starts[n] >= top + self.page:
                break
            shown = min(starts[n + 1], top + self.page) - max(starts[n], top)
            if shown > most:
                best, most = n, shown
        return best

    def position(self):
        """Place and percentage for the status line."""
        number, total = self.place()
        share = self.share()
        return f"{number}/{total}{'' if self.view.complete else '+'}{'  ' if share else ''}{share}"

    def share(self):
        size = len(self.view)
        if self.at_end():
            return "END" if self.file.top or self.file.sub else "ALL"
        if not self.view.complete:
            return ""
        if self.view.is_document:
            done = self.view.rows_before(self.file.top) + self.file.sub
            return f"{100 * done // max(1, self.view.rows_before(size))}%"
        return f"{100 * self.file.top // max(1, size)}%"

    def say(self, text, error=False):
        self.message, self.message_error = text, error

    # Movement.  A position is a line and a row within it.

    def last_position(self):
        """The position that puts the last row at the bottom of the screen."""
        i, need = len(self.view), self.page
        while i > 0 and need > 0:
            i -= 1
            need -= self.height(i)
        return (i, -need if need < 0 else 0)

    def at_end(self):
        if not self.view.complete:
            return False
        rows, i = -self.file.sub, self.file.top
        size = len(self.view)
        while i < size:
            rows += self.height(i)
            if rows > self.page:
                return False
            i += 1
        return True

    def move(self, rows):
        """Scroll by rows, stopping at the ends."""
        i, sub = self.file.top, self.file.sub
        if rows > 0:
            size = len(self.view)
            while rows > 0 and i < size:
                left = self.height(i) - sub
                if rows < left:
                    sub += rows
                    break
                rows -= left
                i, sub = i + 1, 0
                if i >= size - self.page:
                    self.more(self.page * 2)
                    size = len(self.view)
        else:
            rows = -rows
            while rows > 0:
                if rows <= sub:
                    sub -= rows
                    break
                rows -= sub
                if i == 0:
                    sub = 0
                    break
                i -= 1
                sub = self.height(i)
        self.goto(i, sub)

    def goto(self, i, sub=0):
        i = max(0, i)
        if self.view.complete or i >= len(self.view) - self.page:
            limit = self.last_position()
            if (i, sub) > limit:
                i, sub = limit
        self.file.top, self.file.sub = i, sub

    def jump(self, i, sub=0):
        """Move far, remembering where from."""
        self.file.marks["'"] = (self.file.top, self.file.sub)
        self.goto(i, sub)

    def reveal(self, i, char=0):
        """Show a line, scrolling only if it is not on the screen."""
        inner = 0
        if self.view.line(i).wrap and self.wrap:
            for row in self.rows_of(i):
                size = sum(len(s.text) for s in row)
                if char < size:
                    break
                char -= size
                inner += 1
            else:
                inner = max(0, inner - 1)
        row, n, sub = 0, self.file.top, self.file.sub
        while row < self.page and n < i:
            row += self.height(n) - sub
            n, sub = n + 1, 0
        visible = i >= self.file.top and row < self.page and (i > self.file.top or inner >= self.file.sub)
        if visible and i == n and row + inner - (sub if i == self.file.top else 0) < self.page:
            return
        self.file.top, self.file.sub = i, inner
        self.move(-(self.page // 4))  # this also stops at the end
        if self.view.line(i).wrap and not self.wrap:
            column = text_width(self.view.line(i).text[:char])
            if not self.left <= column < self.left + self.text_width():
                self.left = max(0, column - self.text_width() // 2)

    # Input streams

    def more(self, lines):
        """Read ahead if input is waiting, without blocking for long."""
        store = getattr(self.view, "store", None)
        if store is None:
            return
        want = self.file.top + lines
        while store.fd is not None and len(store.lines) < want:
            if not select.select([store.fd], [], [], 0)[0]:
                break
            store.read()
        if store.eager and store.size >= store.file_size:
            store.read()  # this only notices the end

    def read_all(self):
        """Read to the end of the input.  A key press stops waiting for it."""
        store = getattr(self.view, "store", None)
        told = False
        while store is not None and store.fd is not None:
            ready = select.select([store.fd, self.term.fd_in], [], [], 0.3)[0]
            if store.fd in ready:
                store.read()
            elif self.term.fd_in in ready:
                self.keys.extend(self.term.read_keys())
                if self.keys and self.keys[0] in ("C-c", "ESC", "C-g"):
                    self.keys.popleft()
                self.say("Stopped waiting for input")
                return
            elif not told:
                told = True
                self.say("Waiting for input, C-c to stop")
                self.draw()
        if told:
            self.message = None

    # Rendering files

    def show(self, index, wanted=None):
        """Switch to a file, making its view if needed."""
        self.at = index
        self.current = self.selection = None
        self.left = 0
        self.row_cache.clear()
        if self.file.view is None or wanted:
            self.render(wanted=wanted)
        elif self.file.laid != self.settings:
            self.settings -= 1  # it changed while another file was shown
            self.relayout()

    def render(self, wanted=None, keep=False):
        """Run the pipeline of the current file, in the background if slow."""
        state = self.file
        if wanted:
            state.wanted = wanted
        ctx = self.ctx
        try:
            job = self.make_content(ctx, state)
        except PagerError as err:
            return self.rendered(state, None, str(err), keep)
        if not job.slow:
            try:
                return self.rendered(state, job.run(), None, keep)
            except PagerError as err:
                return self.rendered(state, None, str(err), keep)
        state.busy = f"{job.name}…"
        if state.view is None:
            from .doc import Document, Para, Run

            text = [Run(f"Making the {job.name} view of {state.source.title}…", ("italic",))]
            state.view = self.lay(Document([Para(text)]), state)

        def then(result, error):
            state.busy = None
            self.rendered(state, result, error, keep)

        self.submit(job.run, "render", then)

    def rendered(self, state, content, error, keep):
        """Install new content, keeping the position if it is an update."""
        for text in self.ctx.take_warnings():
            self.say(text, True)
        if error:
            self.say(error, True)
            if state.content is None:
                from .doc import Document, Para, Run

                state.view = self.lay(Document([Para([Run(error, ("error",))])]), state)
                state.top = state.sub = 0
            return
        old = state.view if state.content is not None else None
        state.content = content
        new = self.lay(content, state)
        for text in self.ctx.take_warnings():
            self.say(text, True)
        state.view = new
        if state is self.file:
            self.row_cache.clear()
            self.current = self.selection = None
        if old is None or not keep:
            state.top = state.sub = 0
        else:
            state.top, state.sub = moved(old, new, state.top, state.sub)
            state.marks = {k: moved(old, new, *p) for k, p in state.marks.items()}
        if state is self.file:
            self.goto(state.top, state.sub)

    def lay(self, content, state):
        from .doc import Document

        state.laid = self.settings
        if isinstance(content, Document):
            from .layout import layout

            return layout(content, self.ctx, self.diagram_mode, state.modes)
        return content

    def relayout(self):
        """Lay out the current document again after a change of settings."""
        self.settings += 1
        self.row_cache.clear()
        state = self.file
        if state.content is None or not state.view.is_document:
            state.laid = self.settings
            if hasattr(state.view, "_made"):
                state.view._made.clear()
            self.goto(state.top, state.sub)
            return
        old = state.view
        block, offset, total = place_in_block(old, state.top, state.sub)
        new = self.lay(state.content, state)
        state.view = new
        self.current = self.selection = None
        if self.at_block(new, block, offset, total, state):
            self.goto(state.top, state.sub)

    def at_block(self, view, block, offset, total, state):
        """Find a position by block and share of its height."""
        first = next((i for i in range(len(view)) if view.line(i).block >= block), None)
        if first is None:
            state.top = state.sub = 0
            return True
        last = first
        while last < len(view) and view.line(last).block == view.line(first).block:
            last += 1
        height = sum(view.line(i).height for i in range(first, last))
        want = offset if height == total else round(offset * height / max(1, total))
        i = first
        while i < last - 1 and want >= view.line(i).height:
            want -= view.line(i).height
            i += 1
        state.top, state.sub = i, min(want, view.line(i).height - 1)
        return True

    def check_file(self):
        """Render again if the file changed on disk."""
        state = self.file
        source = state.source
        if source.path is None or state.busy:
            return
        now = source.stat()
        if now is None or now == source.signature:
            self.changed_at = None
            return
        # Wait until a save is complete: unchanged since the last look.
        if self.changed_at != now:
            self.changed_at = now
            return
        self.changed_at = None
        self.reload()

    def reload(self, fresh=False):
        state = self.file
        store = getattr(state.view, "store", None)
        now = state.source.stat()
        old = state.source.signature
        text = state.filetype.name in ("text", "ansi") and store is not None and hasattr(store, "feed")
        if (
            text
            and not fresh
            and not state.source.packed
            and not store.squeeze
            and now
            and old
            and now[2] == old[2]
            and now[1] >= old[1] == store.size
        ):
            # A growing log: add what is new.
            with open(state.source.path, "rb") as fp:
                fp.seek(store.size)
                store.feed(fp.read())
            state.source.signature = now
            self.row_cache.clear()
        else:
            try:
                state.source.open()
            except PagerError as err:
                self.say(str(err), True)
                return
            self.render_again(fresh)
        if self.follow:
            self.goto(*self.last_position())

    def render_again(self, fresh):
        self.ctx.fresh = fresh
        self.failed.clear()
        self.ctx.forget_failures()
        try:
            self.render(keep=True)
        finally:
            self.ctx.fresh = False

    def download_again(self):
        """Replace the content of a URL by what it is now."""
        state = self.file
        if state.busy:
            return
        state.busy = "downloading…"

        def then(reply, error):
            state.busy = None
            if error:
                return self.say(error, True)
            state.source.install(reply)
            # Another file or the help may be shown by now.
            shown, self.at = self.at, self.files.index(state)
            try:
                self.render_again(True)
            finally:
                self.at = shown
                self.row_cache.clear()

        self.submit(state.source.download, "download", then)

    # Searching

    def start_search(self, typed, direction, fuzzy=False):
        self.search = Search(typed, self.case, fuzzy, self.cfg["search.fuzzy_gap"], direction)
        self.show_matches = True
        self.current = None
        if self.search.error:
            self.say(self.search.error, True)

    def find(self, step, origin=None):
        """Find the next match from `origin`, the current match or the screen."""
        if origin is None:
            if self.current:
                origin = self.current[0][:2]
            else:
                origin = (self.file.top, -1) if step > 0 else (self.file.top, 0)
        match = self.search.find(self.view, *origin, step)
        if match is None and step > 0 and not self.view.complete:
            at = len(self.view)
            while match is None and not self.view.complete:
                self.message = None
                store = self.view.store
                before = len(store.lines)
                self.read_some()
                match = self.search.find(self.view, max(0, at - 1), -1, step)
                at = len(store.lines)
                if self.keys or (at == before and not self.view.complete):
                    break
        return match

    def read_some(self):
        """Read more input, waiting for it unless a key is pressed."""
        store = self.view.store
        ready = select.select([store.fd, self.term.fd_in], [], [])[0]
        if store.fd in ready:
            for _ in range(16):
                if not store.read() or not select.select([store.fd], [], [], 0)[0]:
                    break
        else:
            self.keys.extend(self.term.read_keys())

    def go_match(self, step, count=1):
        if not self.search or self.search.regex is None:
            return self.say("No previous search", True)
        found = None
        start = (self.file.top, self.file.sub)
        for _ in range(count):
            match = self.find(step)
            if match is None:
                break
            found = self.current = match
        if found is None:
            word = "below" if step > 0 else "above"
            return self.say(f"No match {word}: {self.search.typed}", True)
        self.show_matches = True
        self.reveal(found[0][0], found[0][1])
        if (self.file.top, self.file.sub) != start:
            self.file.marks["'"] = start

    # The mouse.  The terminal keeps what is done with Shift to itself.

    def mouse(self, event):
        button, action, col, row = event
        if button in (64, 65):
            lines = self.cfg["mouse.wheel_lines"]
            self.move(lines if button == 65 else -lines)
            if self.selection and self.selection.active and self.selection.head:
                self.drag()
        elif button == 0 and action == "press":
            self.press(col, row)
        elif button == 0 and action == "drag":
            if self.selection and self.selection.active:
                self.selection.pointer = col, row
                self.drag()
        elif button == 0 and self.selection and self.selection.active:
            self.selection.active = False
            if self.selection.head is None:
                self.selection = None
                self.click(col, row)
            else:
                self.copy_selection()

    def press(self, col, row):
        self.message = self.selection = None
        i = self.line_at(row)[0]
        if row >= self.page or not len(self.view):
            return
        if i < len(self.view) and (button := self.button_at(i, col)):
            self.press_button(i, button)
            return
        region = self.view.region(i) if i < len(self.view) else None
        free = region is None
        if free:
            region = range(len(self.view))
        if not region:
            return
        self.selection = Selection(self.character_at(col, row, region, free), (col, row), free)

    def region(self):
        """The lines that the selection may cover."""
        held = self.selection
        return range(len(self.view)) if held.free else self.view.region(held.anchor[0])

    def drag(self):
        """Extend the selection to the pointer."""
        held = self.selection
        col, row = held.pointer
        held.head = self.character_at(col, min(row, self.page - 1), self.region(), held.free)

    def drag_step(self):
        """Rows to scroll as the pointer is held at an edge of the screen."""
        held = self.selection
        if held is None or not held.active or held.head is None:
            return 0
        row = held.pointer[1]
        region = self.region()
        if row <= 0 < held.pressed and (self.file.top, self.file.sub) > (region[0], 0):
            return -1
        if row >= self.page and self.line_at(self.page - 1)[0] <= region[-1] and not self.at_end():
            return 1
        return 0

    def copy_selection(self):
        text = self.view.selected_text(*self.selection.bounds(), self.selection.free)
        if not text or self.selection.free and not text.strip():
            return
        self.copy(text)

    def copy(self, text):
        self.term.write(T.copy_text(text, self.cfg["mouse.copy_to"]))
        lines = text.count("\n") + 1
        count, unit = (lines, "line") if lines > 1 else (len(text), "character")
        self.say(f"Copied {count} {unit}{'s' if count > 1 else ''}")

    def copy_image(self, result, error):
        """Copy the image that a button has loaded."""
        if error:
            return self.say(error, True)
        mime, data = result
        self.term.write(T.copy_data(mime, data, self.cfg["mouse.copy_to"]))
        size = f"{len(data) / 1000:.0f} kB" if len(data) >= 10_000 else f"{len(data)} bytes"
        return self.say(f"Copied {mime}, {size}")

    def copy_failed(self, status):
        """Tell why the terminal did not take an image."""
        if status == "ENOSYS" and self.cfg["mouse.copy_to"] == "both":
            return  # there is no primary selection here, but there is a clipboard
        why = {"EPERM": "it is not allowed", "EFBIG": "the image is too large", "EBUSY": "the clipboard is busy"}
        self.say(f"The terminal did not copy: {why.get(status, status)}", True)

    def line_at(self, row):
        """The line on a screen row and the row within it."""
        i, sub = self.file.top, self.file.sub + row
        while i < len(self.view) and sub >= (height := self.height(i)):
            i, sub = i + 1, sub - height
        return i, sub

    def button_at(self, i, col):
        """The `Button` at a cell of a line, or None."""
        line = self.view.line(i)
        if line.buttons:
            col -= T.cells(line.prefix) + T.cells(line.spans)
            for span in line.suffix:
                size = T.cells([span])
                if 0 <= col < size:
                    return line.buttons.get(span.text)
                col -= size
        return None

    def press_button(self, i, button):
        """Select and copy what a button stands for."""
        if button.load:
            self.say("Preparing the image…")
            return self.submit(button.load, "copy", self.copy_image)
        region = self.view.button_region(i, button)
        if button.text and not region:
            return self.copy(button.text)
        if not region:
            return self.say("Nothing to copy")
        size = len(self.view.line(region[-1]).shown)
        self.highlight((region[0], self.view.first(region[0], False), 0), (region[-1], size, size))
        return self.copy(button.text) if button.text else self.copy_selection()

    def highlight(self, start, end):
        """Show a selection that the mouse does not change."""
        self.selection = Selection(start, (0, 0))
        self.selection.head = end
        self.selection.active = False

    def click(self, col, row):
        """Follow a link within the document."""
        i, _ = self.line_at(row)
        if not self.view.is_document or i >= len(self.view):
            return
        line = self.view.line(i)
        for scale, spans in ((None, line.prefix), (line.scale, line.spans)):
            for span in spans:
                size = T.cells([span], scale)
                if 0 <= col < size:
                    return self.go_note(span.style.link or "")
                col -= size

    def go_note(self, link):
        """Go from a footnote marker to the footnote, or back."""
        if link.startswith(NOTE):
            other = NOTE_REF + link[len(NOTE) :].rpartition(">")[0] + ">1"
        elif link.startswith(NOTE_REF):
            other = NOTE + link[len(NOTE_REF) :]
        else:
            return
        found = self.view.find_link(other)
        if found is None:
            return self.say("The other end of this link is not shown", True)
        start = (self.file.top, self.file.sub)
        self.reveal(found[0], max(0, found[1]))
        if (self.file.top, self.file.sub) != start:
            self.file.marks["'"] = start
        self.highlight(found, found)

    def character_at(self, col, row, region, free):
        """The character at a cell, or the nearest one of the lines `region`.

        The result is empty beside the text: ``(line, start, start)``.
        """
        i, sub = self.line_at(row)
        if i < region[0]:
            i, col = region[0], -1
        elif i > region[-1]:
            i, col = region[-1], 1 << 30
        line = self.view.line(i)
        first = self.view.first(i, free)
        if not line.wrap:
            before = T.cells(line.prefix)
            size = sum(len(s.text) for s in line.prefix)
            if 0 <= col < before:
                start, end = (n - size for n in T.character_at(line.prefix, col))
            elif col < 0 or line.image is not None:
                start = end = 0 if col >= 0 else first
            else:
                start, end = T.character_at(line.spans, col - before, line.scale)
            return (i, start, end) if start >= first else (i, first, first)
        start, spans = 0, line.spans
        col -= self.gutter()
        if self.wrap:
            rows = self.rows_of(i)
            sub = min(sub, len(rows) - 1)
            spans, start = rows[sub], sum(len(s.text) for r in rows[:sub] for s in r)
        elif col >= 0:
            col += self.left
        if col < 0:
            return i, start, start
        at, end = T.character_at(spans, col)
        return i, start + at, start + end

    # The main loop

    def run(self, commands=()):
        """Show the first file and handle input until the user quits."""
        old = {}
        for sig, handler in (
            (signal.SIGWINCH, self.on_resize),
            (signal.SIGTERM, self.on_term),
            (signal.SIGHUP, self.on_term),
        ):
            old[sig] = signal.signal(sig, handler)
        try:
            for name, args in commands:
                getattr(self, name)(*args)
            while True:
                try:
                    self.step()
                except EOFError:
                    break
        except Quit:
            pass
        finally:
            self.leave()
            for sig, handler in old.items():
                signal.signal(sig, handler)
            if self.pool:
                self.pool.shutdown(wait=False, cancel_futures=True)

    def on_resize(self, *_):
        self.resized = True
        self.poke()

    def on_term(self, *_):
        raise Quit

    def poke(self):
        try:
            os.write(self.wake_w, b"x")
        except OSError:
            pass

    def step(self):
        """Draw, wait for something to happen and handle it."""
        if self.resized:
            self.resized = False
            if self.size_changed():
                self.relayout()
        if self.finish_work():
            pass
        self.more(self.page * 4)
        if not self.keys or self.prompt:
            self.draw()
        if self.keys:
            key = self.keys.popleft()
            if isinstance(key, T.CopyReply):
                return None if key.status == "DONE" else self.copy_failed(key.status)
            return self.mouse(key) if isinstance(key, T.Mouse) else self.key(key)
        store = getattr(self.view, "store", None)
        fds = [self.term.fd_in, self.wake_r]
        # Read ahead of the screen, but let a fast writer wait.
        if (
            store is not None
            and store.fd is not None
            and (store.eager or len(store.lines) < self.file.top + self.page * 4)
        ):
            fds.append(store.fd)
        timeout = self.cfg["watch_interval"] if self.watch or self.follow else None
        if self.drag_step():
            timeout = 0.05
        try:
            ready = select.select(fds, [], [], timeout)[0]
        except InterruptedError:
            return None
        if store is not None and store.fd is not None and store.fd in ready:
            if len(store.lines) <= self.file.top + self.page:
                self.row_cache.clear()  # the last line may have been unfinished
            until = time.monotonic() + 0.02
            while store.read() and store.eager and time.monotonic() < until:
                pass
            if self.follow:
                self.goto(*self.last_position())
        if self.term.fd_in in ready or self.term.pending:
            self.keys.extend(self.term.read_keys())
        elif self.drag_step():
            self.move(self.drag_step())
            self.drag()
        if (self.watch or self.follow) and time.monotonic() - self.last_check >= self.cfg["watch_interval"]:
            self.last_check = time.monotonic()
            self.check_file()
        return None

    def key(self, key):
        if self.prompt:
            return self.prompt.key(key)
        self.message = None
        if not self.sequence and key.isdigit() and len(key) == 1 and (self.number or key != "0"):
            self.number += key
            return None
        if key in ("ESC", "C-g") and (self.sequence or self.number):
            self.sequence, self.number = (), ""
            return None
        seq = (*self.sequence, key)
        if seq[-2:-1] == ("ESC",):  # typed slowly, as less users may
            seq = (*seq[:-2], "M-" + key)
        command = self.keymap.map.get(seq)
        if command is None:
            if seq in self.keymap.prefixes or key == "ESC":
                self.sequence = seq
                return None
            self.sequence, self.number = (), ""
            if key != "C-c":
                self.say(f"{' '.join(seq)} is not bound; press h for help", True)
            self.follow = False if key == "C-c" else self.follow
            return None
        number = int(self.number[:9]) if self.number else None
        self.sequence, self.number = (), ""
        return self.execute(command, number)

    def execute(self, command, number=None):
        return getattr(self, "do_" + command.replace("-", "_"))(number)

    # Commands.  Each takes the number typed before it, or None.

    def do_forward_line(self, n):
        self.move(n or 1)

    def do_backward_line(self, n):
        self.move(-(n or 1))

    def do_forward_page(self, n):
        if n is None and self.at_end():
            if self.at + 1 < len(self.files) and self.help_from is None:
                return self.say("End of file; :n shows the next")
        return self.move(n or max(1, self.page - 1))

    def do_backward_page(self, n):
        self.move(-(n or max(1, self.page - 1)))

    def do_forward_half(self, n):
        self.move(n or max(1, self.page // 2))

    def do_backward_half(self, n):
        self.move(-(n or max(1, self.page // 2)))

    def do_goto_start(self, n):
        if n:
            self.goto_line(n)
        else:
            self.jump(0)

    def goto_line(self, n):
        """Go to a line, or a page of paged content, counting from 1."""
        if self.view.is_document and self.view.pages:
            return self.jump(self.view.pages[min(n, len(self.view.pages)) - 1])
        store = getattr(self.view, "store", None)
        while store is not None and store.fd is not None and len(store.lines) < n + self.page:
            before = len(store.lines)
            self.read_some()
            if self.keys or len(store.lines) == before:
                break
        self.jump(n - 1)

    def do_goto_end(self, n):
        if n:
            return self.goto_line(n)
        self.read_all()
        return self.jump(*self.last_position())

    def do_goto_percent(self, n):
        self.read_all()
        self.jump(min(n or 0, 100) * len(self.view) // 100)

    def do_scroll_right(self, n):
        if self.wrap or self.view.is_document:
            return self.say("Long lines are wrapped; -S chops them")
        self.left += n or self.text_width() // 2
        return None

    def do_scroll_left(self, n):
        self.left = max(0, self.left - (n or self.text_width() // 2))

    def do_next_heading(self, n):
        self.go_heading(1, n or 1)

    def do_previous_heading(self, n):
        self.go_heading(-1, n or 1)

    def go_heading(self, step, count):
        starts = [h[0] for h in self.view.headings]
        if step > 0:
            found = [s for s in starts if s > self.file.top]
        else:
            here = self.file.top + (self.file.sub > 0)
            found = [s for s in starts if s < here][::-1]
        if not found:
            return self.say("No more headings", True)
        return self.jump(found[min(count, len(found)) - 1])

    def do_set_mark(self, _):
        self.prompt = OneKey(self, "mark: ", lambda k: self.file.marks.__setitem__(k, (self.file.top, self.file.sub)))

    def do_goto_mark(self, _):
        def go(key):
            if key == "^":
                return self.jump(0)
            if key == "$":
                return self.do_goto_end(None)
            place = self.file.marks.get("'" if key == "C-x" else key)
            return self.jump(*place) if place else self.say(f"No mark {key}", True)

        self.prompt = OneKey(self, "goto mark: ", go)

    def do_search_forward(self, n):
        self.prompt = SearchPrompt(self, "/", 1, n or 1)

    def do_search_backward(self, n):
        self.prompt = SearchPrompt(self, "?", -1, n or 1)

    def do_isearch_forward(self, _):
        self.prompt = Isearch(self, 1)

    def do_isearch_backward(self, _):
        self.prompt = Isearch(self, -1)

    def do_search_next(self, n):
        self.go_match(self.search.direction if self.search else 1, n or 1)

    def do_search_previous(self, n):
        self.go_match(-self.search.direction if self.search else 1, n or 1)

    def do_toggle_highlight(self, _):
        self.show_matches = not self.show_matches

    def do_toggle_case(self, _):
        modes = ("smart", "ignore", "sensitive")
        self.case = modes[(modes.index(self.case) + 1) % 3]
        if self.search:
            old = self.search
            self.start_search(old.typed, old.direction, old.fuzzy)
        self.say(f"Search case: {self.case}")

    def do_toggle_wrap(self, _):
        self.wrap = not self.wrap
        self.left = 0
        self.file.sub = 0
        self.row_cache.clear()
        self.goto(self.file.top)
        self.say("Wrap long lines" if self.wrap else "Chop long lines; arrow keys scroll sideways")

    def do_toggle_line_numbers(self, _):
        self.numbers = not self.numbers
        self.row_cache.clear()
        self.goto(self.file.top, 0)
        if self.view.is_document:
            self.say("Line numbers show in text and code views")

    def do_toggle_diagrams(self, _):
        modes = ("image", "code", "both")
        self.diagram_mode = modes[(modes.index(self.diagram_mode) + 1) % 3]
        self.file.modes.clear()
        self.relayout()
        self.say(f"Diagrams: {self.diagram_mode}")

    def do_toggle_diagram(self, _):
        from .diagrams import engine_of
        from .doc import Code, Document

        if not isinstance(self.file.content, Document):
            return self.say("No diagrams here", True)
        shown, row, i = [], -self.file.sub, self.file.top
        while row < self.page and i < len(self.view):
            shown.append(self.view.line(i).block)
            row += self.height(i)
            i += 1
        # Blocks are numbered in the order that they were laid out.
        number = 0
        for block in self.file.content.blocks:
            if isinstance(block, Code) and block.role == "metadata" and not self.cfg["document.show_metadata"]:
                continue
            number += 1
            if number in shown and isinstance(block, Code) and engine_of(self.cfg, block.lang):
                modes = ("image", "code", "both")
                now = self.file.modes.get(number, self.diagram_mode)
                self.file.modes[number] = modes[(modes.index(now) + 1) % 3]
                self.relayout()
                return self.say(f"Diagram: {self.file.modes[number]}")
        return self.say("No diagram on screen", True)

    def switch_pipeline(self, choose):
        from .pipeline import missing, pipelines

        if self.help_from is not None or self.file.busy:
            return None
        found = pipelines(self.cfg, self.file.filetype.key)
        usable = [n for n, stages in found.items() if not missing(self.cfg, stages)]
        name = choose(usable)
        if name is None or name == self.file.pipeline:
            return self.say("No other pipeline for this type", True)
        self.file.view = None if self.file.content is None else self.file.view
        share = self.file.top / max(1, len(self.view))
        self.render(wanted=name)
        if not self.file.busy:
            self.goto(int(share * len(self.view)))
        return self.say(f"Pipeline: {name}") if not self.message_error or not self.message else None

    def do_next_pipeline(self, _):
        self.switch_pipeline(
            lambda names: (
                names[(names.index(self.file.pipeline) + 1) % len(names)] if self.file.pipeline in names else names[0]
            )
        )

    def do_toggle_typeset(self, _):
        from .pipeline import pipelines

        found = pipelines(self.cfg, self.file.filetype.key)
        typeset = [n for n, stages in found.items() if stages[-1] == "pdf-pages"]

        def choose(names):
            if self.file.pipeline in typeset:
                return next((n for n in names if n not in typeset), None)
            return next((n for n in names if n in typeset), None)

        self.switch_pipeline(choose)

    def do_next_theme(self, _):
        from .theme import available

        names = sorted(available())
        name = names[(names.index(self.ctx.theme.name) + 1) % len(names)]
        try:
            self.ctx.set_theme(name)
        except PagerError as err:
            return self.say(str(err), True)
        self.relayout()
        return self.say(f"Theme: {name}")

    def zoom(self, factor):
        self.ctx.zoom = min(8.0, max(0.2, self.ctx.zoom * factor)) if factor else 1.0
        self.relayout()
        self.say(f"Zoom: {self.ctx.zoom:.0%}")

    def do_zoom_in(self, _):
        self.zoom(1.25)

    def do_zoom_out(self, _):
        self.zoom(0.8)

    def do_zoom_reset(self, _):
        self.zoom(0)

    def do_download_images(self, _):
        from .doc import Document
        from .remote import document_urls, fetch

        state, ctx = self.file, self.ctx
        if not isinstance(state.content, Document):
            return self.say("Only rendered documents have images to download", True)
        if not ctx.caps.graphics:
            return self.say("This terminal can not show images", True)
        found = document_urls(state.content.blocks)
        urls = [u for u in found if u not in ctx.remote and u not in self.downloads]
        if not urls:
            waiting = self.downloads.intersection(found)
            return self.say("Still downloading" if waiting else "No remote images left to download")
        self.downloads.update(urls)
        self.download_errors = []

        def start(url):
            def then(path, error):
                self.downloads.discard(url)
                if error:
                    self.download_errors.append(error)
                else:
                    ctx.remote[url] = path
                    self.relayout()
                if self.download_errors and not self.downloads:
                    count = len(self.download_errors)
                    more = f" (and {count - 1} more failed)" if count > 1 else ""
                    self.say(self.download_errors[0] + more, True)

            self.submit(lambda: fetch(ctx.cache, url, self.cfg["image.download_timeout"]), "download", then)

        for url in urls:
            start(url)
        return self.say(f"Downloading {len(urls)} image{'s' if len(urls) > 1 else ''}")

    def do_toggle_watch(self, _):
        if self.file.source.path is None:
            return self.say(f"Can not watch {self.file.source.origin}", True)
        self.watch = not self.watch
        return self.say("Watching for changes" if self.watch else "Not watching")

    def do_follow_end(self, _):
        self.follow = not self.follow
        if self.follow:
            self.more(1 << 30)
            self.goto(*self.last_position())
        self.say("Following; F or C-c stops" if self.follow else "Not following")

    def do_reload(self, _):
        if self.file.source.url:
            return self.download_again()
        if self.file.source.path is None:
            return self.say("Can not read standard input again", True)
        return self.reload(fresh=True)

    def do_repaint(self, _):
        # Clearing the whole screen at once would make kitty drop the images.
        self.term.write(self.forget_images())
        self.shown = None
        self.row_cache.clear()

    def do_edit(self, _):
        import shlex
        import subprocess

        path = self.file.source.path
        if path is None:
            return self.say(f"Can not edit {self.file.source.origin}", True)
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        line = [] if self.view.is_document else [f"+{self.file.top + 1}"]
        self.leave()
        try:
            subprocess.call([*shlex.split(editor), *line, path], stdin=self.term.fd_in)
        except (OSError, ValueError) as err:
            self.say(f"{editor}: {err}", True)
        self.enter()
        if self.file.source.stat() != self.file.source.signature:
            self.reload()
        return None

    def do_next_file(self, n):
        self.go_file(self.at + (n or 1))

    def do_previous_file(self, n):
        self.go_file(self.at - (n or 1))

    def go_file(self, index):
        if self.help_from is not None:
            return None
        if not 0 <= index < len(self.files):
            return self.say("No next file" if index > self.at else "No previous file", True)
        return self.show(index)

    def do_file_info(self, _):
        state = self.file
        number, total = self.place()
        unit = "page" if self.view.is_document and self.view.pages else "line"
        kind = state.filetype
        self.say(
            f"{state.source.name}: {unit} {number} of {total}{'' if self.view.complete else '+'}, "
            f"{kind.lang or kind.name} ({kind.why}), pipeline {state.pipeline}"
        )

    def do_help(self, _):
        if self.help_from is not None:
            return
        from .detect import FileType
        from .source import Source

        state = FileState(Source(name="help"), FileType("text"))
        state.content = help_document(self.keymap)
        state.view = self.lay(state.content, state)
        self.help_from = self.at
        self.files.append(state)
        self.at = len(self.files) - 1
        self.row_cache.clear()
        self.current = self.selection = None

    def do_suspend(self, _):
        self.leave()
        os.kill(0, signal.SIGTSTP)  # the whole pipeline, as the shell expects
        self.enter()
        if self.size_changed():
            self.relayout()

    def do_interrupt(self, _):
        self.follow = False

    def do_quit(self, _):
        if self.help_from is None:
            raise Quit
        self.files.pop()
        self.at, self.help_from = self.help_from, None
        self.row_cache.clear()
        self.current = self.selection = None

    # Commands given at start, as in "many +/word file"

    def start_command(self, text):
        """Run a command in the style of less, such as "G", "100" or "/word"."""
        if text[:1] in "/?" and text[1:]:
            self.start_search(text[1:], 1 if text[0] == "/" else -1)
            self.go_match(1 if text[0] == "/" else -1)
        elif text.isdigit():
            self.goto_line(int(text))
        else:
            self.keys.extend(T.decode_keys(text.encode()))


def place_in_block(view, top, sub):
    """Describe a position as ``(block, rows into it, rows of it)``."""
    if not len(view):
        return 0, 0, 1
    top = min(top, len(view) - 1)
    block = view.line(top).block
    first = view.block_start(top)
    before = sum(view.line(i).height for i in range(first, top)) + sub
    last = top
    while last < len(view) and view.line(last).block == block:
        last += 1
    return block, before, sum(view.line(i).height for i in range(first, last))


def moved(old, new, top, sub):
    """Where a position of the old view is in an edited version of it.

    Lines before the first difference and after the last one are the same, so
    the position moves with them.  Between those, look for the same text.
    """

    def same(a, b):
        return a.text == b.text and a.height == b.height

    a, b = len(old), len(new)
    head = 0
    limit = min(a, b)
    while head < limit and head <= top and same(old.line(head), new.line(head)):
        head += 1
    if top < head:
        return top, sub
    tail = 0
    while tail < limit - head and same(old.line(a - 1 - tail), new.line(b - 1 - tail)):
        tail += 1
    if top >= a - tail:
        return top + b - a, sub
    return find_context(old, new, top, head, b - tail) or (min(top, max(0, b - 1)), 0)


def find_context(old, new, top, start, end):
    """Find where the text at `top` went, within lines of the new view."""
    for off in (*range(12), *range(-1, -6, -1)):
        at = top + off
        if not 0 <= at < len(old) or not old.line(at).text.strip():
            continue
        text = old.line(at).text
        best = None
        for i in range(start, end):
            if new.line(i).text != text:
                continue
            # Prefer the place whose surroundings are most alike.
            score = sum(
                0 <= at + d < len(old) and 0 <= i + d < len(new) and old.line(at + d).text == new.line(i + d).text
                for d in range(-6, 7)
            )
            if best is None or (score, -abs(i - at)) > best[0]:
                best = (score, -abs(i - at)), i
        if best:
            return max(0, best[1] - off), 0
    return None


def help_document(keymap):
    from .doc import Document, Heading, Para, Run, Table

    rows = []
    for command, (text, _) in COMMANDS.items():
        keys = []
        for key in keymap.keys_of(command):
            keys += [Run(" ")] * bool(keys) + [Run(key, ("kbd",))]
        rows.append([keys or [Run("unbound", ("tag",))], [Run(text)], [Run(command, ("tag",))]])
    about = "N is a number typed before a key. Change keys in the [keys] table of the configuration file."
    head = [[[Run("Keys")], [Run("Action")], [Run("Command")]]]
    return Document([Heading(1, [Run("Key bindings")]), Para([Run(about)]), Table(head, rows, [])])


class OneKey:
    """A prompt for a single key."""

    def __init__(self, viewer, label, act):
        self.viewer, self.label, self.act = viewer, label, act

    def spans(self, theme, cols):
        return [Span(self.label, theme("prompt"))]

    def column(self):
        return len(self.label)

    def key(self, key):
        self.viewer.prompt = None
        if key not in ("ESC", "C-g", "C-c"):
            self.act(key)


class Entry:
    """A one line editor."""

    def __init__(self):
        self.text = ""
        self.pos = 0

    def edit(self, key):
        """Apply an editing key, returning whether it was one."""
        t, p = self.text, self.pos
        if key == "SPC":
            key = " "
        if len(key) == 1:
            self.text, self.pos = t[:p] + key + t[p:], p + 1
        elif key in ("DEL", "C-h"):
            self.text, self.pos = t[: max(0, p - 1)] + t[p:], max(0, p - 1)
        elif key in ("<delete>", "C-d"):
            self.text = t[:p] + t[p + 1 :]
        elif key in ("<left>", "C-b"):
            self.pos = max(0, p - 1)
        elif key in ("<right>", "C-f"):
            self.pos = min(len(t), p + 1)
        elif key in ("<home>", "C-a"):
            self.pos = 0
        elif key in ("<end>", "C-e"):
            self.pos = len(t)
        elif key == "C-k":
            self.text = t[:p]
        elif key == "C-u":
            self.text, self.pos = t[p:], 0
        elif key in ("C-w", "M-DEL"):
            start = len(t[:p].rstrip().rpartition(" ")[0])
            start += 1 if start else 0
            self.text, self.pos = t[:start] + t[p:], start
        else:
            return False
        return True


class History:
    """Search terms of this and earlier sessions."""

    def __init__(self):
        from . import paths

        self.path = os.path.join(paths.state_dir(), "history")
        self.items = []
        try:
            with open(self.path, encoding="utf-8", errors="replace") as fp:
                self.items = [x for x in fp.read().split("\n") if x][-500:]
        except OSError:
            pass

    def add(self, text):
        if not text or "\n" in text or self.items[-1:] == [text]:
            return
        self.items.append(text)
        from . import paths

        try:
            paths.private_dir(os.path.dirname(self.path))
            with open(self.path, "a", encoding="utf-8", errors="replace") as fp:
                fp.write(text + "\n")
        except OSError:
            pass


class SearchPrompt(Entry):
    """The less-style prompt for a regular expression."""

    def __init__(self, viewer, label, direction, count):
        super().__init__()
        self.viewer, self.label, self.direction, self.count = viewer, label, direction, count
        if viewer.history is None:
            viewer.history = History()
        self.index = len(viewer.history.items)

    def spans(self, theme, cols):
        return [Span(self.label, theme("prompt")), Span(clean(self.text), PLAIN)]

    def column(self):
        return 1 + text_width(clean(self.text[: self.pos]))

    def key(self, key):
        viewer = self.viewer
        items = viewer.history.items
        if key == "RET":
            viewer.prompt = None
            if self.text:
                viewer.history.add(self.text)
                viewer.start_search(self.text, self.direction)
            elif viewer.search:
                viewer.search.direction = self.direction
            viewer.go_match(self.direction, self.count)
        elif key in ("ESC", "C-g", "C-c") or (key in ("DEL", "C-h") and not self.text):
            viewer.prompt = None
        elif key in ("<up>", "C-p", "<down>", "C-n"):
            self.index += -1 if key in ("<up>", "C-p") else 1
            self.index = max(0, min(self.index, len(items)))
            self.text = items[self.index] if self.index < len(items) else ""
            self.pos = len(self.text)
        else:
            self.edit(key)


class Isearch(Entry):
    """Emacs-style incremental search, with fuzzy matching.

    ESC or RET stops and keeps the search for the n and N keys.  C-g goes back
    to where the search began.
    """

    def __init__(self, viewer, direction):
        super().__init__()
        self.viewer = viewer
        self.direction = direction
        self.start = (viewer.file.top, viewer.file.sub)
        self.before = (viewer.search, viewer.current)
        self.failing = False
        self.trail = []  # positions to return to when typing is undone
        self.count = ""

    def spans(self, theme, cols):
        label = ("Failing fuzzy" if self.failing else "Fuzzy") + (
            " search" if self.direction > 0 else " search backward"
        )
        style = theme("error" if self.failing else "prompt")
        return [Span(f"{label}: ", style), Span(clean(self.text), PLAIN), Span(self.count, theme("meta"))]

    def column(self):
        label = ("Failing fuzzy" if self.failing else "Fuzzy") + (
            " search" if self.direction > 0 else " search backward"
        )
        return len(label) + 2 + text_width(clean(self.text[: self.pos]))

    def update(self, origin):
        viewer = self.viewer
        self.failing = False
        self.count = ""
        if not self.text.strip():
            viewer.search = viewer.current = None
            viewer.goto(*self.start)
            return
        viewer.start_search(self.text, self.direction, fuzzy=True)
        self.seek(origin)

    def seek(self, origin):
        viewer = self.viewer
        match = viewer.find(self.direction, origin)
        if match is None:
            self.failing = True
            return
        viewer.current = match
        viewer.reveal(match[0][0], match[0][1])

    def key(self, key):
        viewer = self.viewer
        if key in ("C-s", "C-r"):
            step = 1 if key == "C-s" else -1
            if not self.text:
                last = self.before[0]
                self.direction = step
                if last:
                    self.text, self.pos = last.typed, len(last.typed)
                    self.update(self.origin())
                return
            turned = step != self.direction
            wrapped = self.failing and not turned
            self.direction = viewer.search.direction = step
            self.failing = False
            if wrapped:
                self.seek((-1, 0) if step > 0 else (len(viewer.view) - 1, 1 << 30))
            else:
                self.seek(viewer.current[0][:2] if viewer.current else self.origin())
        elif key in ("ESC", "RET"):
            self.stop()
        elif key in ("C-g", "C-c"):
            viewer.prompt = None
            viewer.search, viewer.current = self.before
            viewer.goto(*self.start)
        elif key in ("DEL", "C-h") and not self.text:
            self.stop()
        else:
            old = self.text
            here = viewer.current[0] if viewer.current else None
            if not self.edit(key):
                # Any other key ends the search and does its usual work.
                self.stop()
                viewer.keys.appendleft(key)
                return
            if self.text == old:
                return
            if len(self.text) > len(old) and here:
                # Stay on a match that still fits what is typed.
                self.trail.append((old, here[:2]))
                self.update((here[0], here[1] - self.direction))
            else:
                place = None
                while self.trail and len(self.trail[-1][0]) >= len(self.text):
                    text, place = self.trail.pop()
                self.update((place[0], place[1] - self.direction) if place else self.origin())

    def origin(self):
        top = self.start[0]
        if self.direction > 0:
            return top, -1
        # Searching backward begins at the bottom of the screen.
        viewer = self.viewer
        i, rows = top, -self.start[1]
        while i < len(viewer.view) - 1 and rows + viewer.height(i) < viewer.page:
            rows += viewer.height(i)
            i += 1
        return i, 1 << 30

    def stop(self):
        viewer = self.viewer
        viewer.prompt = None
        if not self.text:
            viewer.search, viewer.current = self.before
            return
        if viewer.history is None:
            viewer.history = History()
        if (viewer.file.top, viewer.file.sub) != self.start:
            viewer.file.marks["'"] = self.start
