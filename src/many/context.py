"""State shared by the stages that turn a source into a view."""

import threading

from .errors import PagerError


class DiagramJob:
    __slots__ = ("path", "error", "started")

    def __init__(self):
        self.path = None
        self.error = None
        self.started = False


class Context:
    """Settings, terminal properties and services for one render."""

    def __init__(self, cfg, cache, caps, theme_name=None, color=True):
        self.cfg = cfg
        self.cache = cache
        self.caps = caps
        self.color = color
        self.cols = 80
        self.rows = 24
        self.zoom = 1.0
        self.folder = "."
        self.base = "."  # folder or URL that links and images are relative to
        self.filetype = None
        self.mouse = False  # source blocks get a button to copy them
        self.fresh = False  # do not reuse typeset results
        self.warnings = []
        self.remote = {}  # URL to file of the images downloaded so far
        # Called as submit(function, on_done) to work in the background.
        # Without it, work is done at once.
        self.submit = None
        self._diagrams = {}
        self._lock = threading.Lock()
        self.set_theme(theme_name or cfg["theme.name"])

    def set_theme(self, name):
        from .theme import Theme

        variant = self.cfg["theme.variant"]
        if variant == "auto":
            variant = self.caps.variant
        self.theme = Theme(name, variant, self.caps.background, self.color)

    @property
    def cell(self):
        return self.caps.cell

    @property
    def foreground(self):
        return self.caps.foreground or ("#d8dae0" if self.theme.variant == "dark" else "#24262c")

    def warn(self, message):
        with self._lock:
            if message not in self.warnings:
                self.warnings.append(message)

    def take_warnings(self):
        with self._lock:
            out, self.warnings = self.warnings, []
        return out

    def diagram(self, text, engine):
        """The job drawing a diagram, started on first use."""
        from . import diagrams

        key = (engine, text, self.theme.name, self.theme.variant)
        job = self._diagrams.get(key)
        if job is None:
            job = self._diagrams[key] = DiagramJob()
        if not job.started:
            job.started = True

            def work():
                try:
                    job.path = diagrams.render(self, text, engine)
                except PagerError as err:
                    job.error = str(err)
                except OSError as err:
                    job.error = f"{engine}: {err}"

            if self.submit:
                self.submit(work, "diagram")
            else:
                work()
        return job

    def forget_failures(self):
        """Let failed diagrams be tried again."""
        self._diagrams = {k: j for k, j in self._diagrams.items() if not j.error}
