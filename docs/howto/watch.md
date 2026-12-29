# Follow a file as it changes

```sh
many --watch notes.md        # keeps your place when the file is saved
many --watch -T paper.tex    # typeset again on each save
many +F build.log            # stay at the end of a growing file
```

`W` turns watching on and off, `F` follows the end, and `R` renders again at once.
If typesetting fails, the last good view stays and the status line shows the error.
