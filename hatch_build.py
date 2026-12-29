"""Makes the HTML pages of docs/ when a source distribution is built, as by `uv build`.

Installing the program does not run this, so that needs no pandoc.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class DocsHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if shutil.which("pandoc"):
            subprocess.run([sys.executable, str(Path(self.root, "scripts", "docs.py"))], check=True)
        else:
            self.app.display_warning("pandoc not found: the HTML pages in docs/ are not refreshed")
