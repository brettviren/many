"""Exceptions with messages meant for the user."""


class PagerError(Exception):
    """An expected failure.  The message is shown without a traceback."""


class ToolError(PagerError):
    """An external helper program failed or is missing."""

    def __init__(self, message, log=""):
        super().__init__(message)
        self.log = log
