#!/usr/bin/env python3
"""Take the pictures in docs/screenshots/ of many running in kitty.

This needs kitty, Xvfb and ImageMagick, and the programs that draw diagrams.
Each picture has its own X server, so nothing shows on the desktop, and the
configuration of the user is not read.  Run it with `uv run scripts/screenshots.py`,
with the names of pictures to take only those.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/screenshots"
MESA = "/usr/share/glvnd/egl_vendor.d/50_mesa.json"

DARK = {"background": "#0e1715", "foreground": "#d7e2d9"}
LIGHT = {"background": "#fbfdf9", "foreground": "#1b2a25"}
SIZE = (1280, 960)
ROUNDS = 3  # how deep index.png shows itself


# Name: arguments of many, keys to press, size and colors.
SHOTS = {
    "index": (["--set", "image.max_height=0.6", "--set", "image.upscale=1", "docs/index.md"], [], (1280, 1240), DARK),
    "markdown": (["examples/tour.md"], [], SIZE, DARK),
    "code": (["examples/tour.md"], ["]" * 4], SIZE, DARK),
    "diagrams": (["examples/tour.md"], ["]" * 6], (1280, 1080), DARK),
    "org": (["examples/tour.org"], [], SIZE, DARK),
    "light": (["--theme", "gruvbox", "examples/tour.org"], ["]" * 4], SIZE, LIGHT),
    "source": (["-N", "src/many/style.py"], [], SIZE, DARK),
    "search": (["src/many/cache.py"], ["\x13", "cachdir"], SIZE, DARK),
    "typeset": (["-T", "examples/tour.md"], [], (1280, 1240), DARK),
}


class Kitty:
    def __init__(self, args, size, colors, options, folder):
        self.socket = f"unix:{folder}/socket"
        self.log = open(f"{folder}/log", "w+")
        read, write = os.pipe()
        screen = f"{size[0]}x{size[1]}x24"
        env = {**os.environ, "XDG_CACHE_HOME": options.cache, "XDG_CONFIG_HOME": folder, "LIBGL_ALWAYS_SOFTWARE": "1"}
        for name in [n for n in env if n.startswith("KITTY_")] + ["WAYLAND_DISPLAY", "LESS"]:
            env.pop(name, None)
        if os.path.exists(MESA):  # other drivers may fail where there is no graphics card
            env |= {"__EGL_VENDOR_LIBRARY_FILENAMES": MESA, "__GLX_VENDOR_LIBRARY_NAME": "mesa"}
        self.server = subprocess.Popen(
            [options.xvfb, "-displayfd", str(write), "-screen", "0", screen, "-nolisten", "tcp"],
            pass_fds=[write], env=env, stdout=self.log, stderr=self.log,
        )  # fmt: skip
        os.close(write)
        with os.fdopen(read) as fp:
            env["DISPLAY"] = ":" + fp.readline().strip()
        settings = {
            **colors, "font_family": options.font, "font_size": 14, "window_padding_width": 8,
            "remember_window_size": "no", "initial_window_width": size[0], "initial_window_height": size[1],
            "allow_remote_control": "yes", "update_check_interval": 0,
        }  # fmt: skip
        command = ["kitty", "--config", "NONE", "--listen-on", self.socket]
        for name, value in settings.items():
            command += ["-o", f"{name}={value}"]
        command += [sys.executable, "-m", "many", "--no-config", *args]
        self.env = env
        self.ready, self.start = False, time.monotonic()
        self.proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=self.log, stderr=self.log)

    def remote(self, *args):
        return subprocess.run(["kitty", "@", "--to", self.socket, *args], env=self.env, capture_output=True, text=True)

    def frame(self):
        done = subprocess.run(["import", "-window", "root", "png:-"], env=self.env, capture_output=True)
        return subprocess.run(
            ["magick", "-", "+set", "date:create", "+set", "date:modify", "+set", "date:timestamp", "-strip", "png24:-"],
            input=done.stdout, capture_output=True,
        ).stdout  # fmt: skip

    def settled(self, timeout=20, still=0.8):
        """The screen, once there is text on it and it has not changed for a while."""
        end = time.monotonic() + timeout
        last, since = None, time.monotonic()
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                break
            if not self.ready:
                self.ready = self.remote("ls").returncode == 0
                if not self.ready and time.monotonic() - self.start > 10:
                    break
                time.sleep(0.1)
                continue
            now = self.frame()
            if now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since > still:
                text = self.remote("get-text").stdout
                # An ellipsis marks work that goes on.  It may have ended since the last frame.
                if text.strip() and "…" not in text and self.frame() == now:
                    return now
            time.sleep(0.15)
        self.log.seek(0)
        raise RuntimeError(f"the screen did not settle:\n{self.log.read()[-500:]}")

    def close(self):
        for proc in (self.proc, self.server):
            proc.terminate()
            proc.wait(10)
        self.log.close()


def take(name, options):
    args, keys, size, colors = SHOTS[name]
    with tempfile.TemporaryDirectory() as folder:
        kitty = Kitty(args, size, colors, options, folder)
        try:
            picture = kitty.settled()
            for key in keys:
                kitty.remote("send-text", key)
                picture = kitty.settled(still=0.6)
        finally:
            kitty.close()
    (OUT / f"{name}.png").write_bytes(picture)
    return name


def take_index(options):
    """The page index.md holds a picture of itself, so take it again and again."""
    (OUT / "index.png").unlink(missing_ok=True)
    for _ in range(1 + ROUNDS):
        take("index", options)


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("names", nargs="*", metavar="NAME", help=f"pictures to take, of: {', '.join(SHOTS)}")
    parser.add_argument("--xvfb", default="Xvfb", help="the Xvfb program")
    parser.add_argument("--font", default="FantasqueSansM Nerd Font Mono", help="font family")
    options = parser.parse_args()
    names = options.names or list(SHOTS)
    if unknown := set(names) - set(SHOTS):
        parser.error(f"no picture named {', '.join(sorted(unknown))}")
    if lacking := [p for p in ("kitty", options.xvfb, "import", "magick") if not shutil.which(p)]:
        sys.exit(f"screenshots: missing {', '.join(lacking)}")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as options.cache, ThreadPoolExecutor(4) as pool:
        jobs = {n: pool.submit(take_index, options) if n == "index" else pool.submit(take, n, options) for n in names}
        failed = False
        for name, job in jobs.items():
            try:
                job.result()
                print(f"docs/screenshots/{name}.png")
            except (RuntimeError, OSError) as err:
                failed = True
                print(f"{name}: {err}", file=sys.stderr)
    sys.exit(failed)


if __name__ == "__main__":
    main()
