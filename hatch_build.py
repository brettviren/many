"""Makes files that are built from others.

- The manual page, for a wheel and so whenever the program is installed.
- The HTML pages of docs/, for a source distribution, as by `uv build`.
  Installing the program does not do this, so that needs no pandoc.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class MadeFilesHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if self.target_name == "wheel":
            page = Path(self.root, "build", "many.1")
            self.run("man.py", page)
            build_data["shared_data"][str(page)] = "share/man/man1/many.1"
        elif shutil.which("pandoc"):
            self.run("docs.py")
        else:
            self.app.display_warning("pandoc not found: the HTML pages in docs/ are not refreshed")

    def run(self, script, *args):
        subprocess.run([sys.executable, str(Path(self.root, "scripts", script)), *map(str, args)], check=True)
