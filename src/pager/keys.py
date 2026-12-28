"""Viewer commands and their default keys, which follow less and Emacs."""

# Command name to (description, default keys).
COMMANDS = {
    "forward-line": ("Forward one line (or N)", "j e C-n C-e RET <down>"),
    "backward-line": ("Backward one line (or N)", "k y C-p C-y C-k <up>"),
    "forward-page": ("Forward one window (or N lines)", "SPC f C-f C-v <next> z"),
    "backward-page": ("Backward one window (or N lines)", "b C-b M-v <prior> w DEL S-SPC"),
    "forward-half": ("Forward half a window", "d C-d"),
    "backward-half": ("Backward half a window", "u C-u"),
    "goto-start": ("Go to the start (or line or page N)", "g < M-< <home> C-<home>"),
    "goto-end": ("Go to the end (or line or page N)", "G > M-> <end> C-<end>"),
    "goto-percent": ("Go to N percent", "p %"),
    "scroll-right": ("Scroll right half a window (or N columns)", "<right> M-) M-f"),
    "scroll-left": ("Scroll left half a window (or N columns)", "<left> M-( M-b"),
    "next-heading": ("Next section heading", "] C-c_C-n"),
    "previous-heading": ("Previous section heading", "[ C-c_C-p"),
    "set-mark": ("Mark this position with the letter that follows", "m"),
    "goto-mark": ("Go to the mark named by the letter that follows, ' for the last position", "' C-x_C-x"),
    "search-forward": ("Search forward for a regular expression", "/"),
    "search-backward": ("Search backward for a regular expression", "?"),
    "isearch-forward": ("Fuzzy search forward as you type", "C-s"),
    "isearch-backward": ("Fuzzy search backward as you type", "C-r"),
    "search-next": ("Next match (or the Nth)", "n"),
    "search-previous": ("Previous match (or the Nth)", "N"),
    "toggle-highlight": ("Show or hide search highlighting", "M-u"),
    "toggle-case": ("Cycle the case sensitivity of searches", "-_i"),
    "toggle-wrap": ("Wrap or chop long lines", "-_S"),
    "toggle-line-numbers": ("Show or hide line numbers", "-_N"),
    "toggle-diagrams": ("Show diagrams as image, code or both", "t"),
    "toggle-diagram": ("The same, only for the first diagram on screen", "T"),
    "next-pipeline": ("Show the file with its next pipeline, eg typeset", "P"),
    "toggle-typeset": ("Switch between the typeset and the usual view", "V"),
    "next-theme": ("Use the next color theme", "M-t"),
    "zoom-in": ("Enlarge pages and images", "+"),
    "zoom-out": ("Shrink pages and images", "_"),
    "zoom-reset": ("Reset the size of pages and images", "M-0"),
    "download-images": ("Download and show remote images", "D"),
    "toggle-watch": ("Follow changes to the file, on or off", "W"),
    "follow-end": ("Go to the end and follow the file as it grows", "F"),
    "reload": ("Read and render the file again", "R"),
    "repaint": ("Repaint the screen", "r C-l"),
    "edit": ("Edit the file with $VISUAL or $EDITOR", "v"),
    "next-file": ("Next file", ":_n"),
    "previous-file": ("Previous file", ":_p"),
    "file-info": ("Describe the file and position", "= C-g :_f"),
    "help": ("Show the key bindings", "h H C-h <f1>"),
    "suspend": ("Suspend to the shell", "C-z"),
    "interrupt": ("Stop waiting or following", "C-c_C-c"),
    "quit": ("Quit, or leave help", "q Q :_q Z_Z C-x_C-c"),
}


def normalize(spec):
    """Split a key sequence as written by a user, "C-x C-c", into a tuple."""
    out = []
    for word in spec.split():
        mods = ""
        while len(word) > 2 and word[1] == "-" and word[0] in "CMSs":
            mods, word = mods + word[:2], word[2:]
        word = {"Space": "SPC", "Enter": "RET", "Return": "RET", "Escape": "ESC", "Tab": "TAB",
                "Backspace": "DEL", "PageUp": "<prior>", "PageDown": "<next>"}.get(word, word)  # fmt: skip
        out.append(mods + word)
    # "ESC v" is how less writes what Emacs calls M-v.
    joined = []
    for key in out:
        if joined and joined[-1] == "ESC":
            joined[-1] = "M-" + key
        else:
            joined.append(key)
    return tuple(joined)


class Keymap:
    """Maps key sequences to commands."""

    def __init__(self, user=None):
        self.map = {}
        self.problems = []
        for command, (_, keys) in COMMANDS.items():
            for key in keys.split():
                # Underscores join sequences here, except the key "_" itself.
                seq = (key,) if key == "_" else tuple(key.split("_"))
                self.map[seq] = command
        for key, command in (user or {}).items():
            seq = normalize(key)
            if not command:
                self.map.pop(seq, None)
            elif command in COMMANDS:
                for other in [s for s in self.map if s[: len(seq)] == seq or seq[: len(s)] == s]:
                    del self.map[other]
                self.map[seq] = command
            else:
                self.problems.append(f"config: keys: unknown command {command!r}")
        self.prefixes = {seq[:n] for seq in self.map for n in range(1, len(seq))}

    def keys_of(self, command):
        return [" ".join(seq) for seq, name in self.map.items() if name == command]
