# Follow a file as it changes

```sh
pager --watch notes.md        # keeps your place when the file is saved
pager --watch -T paper.tex    # typeset again on each save
pager +F build.log            # stay at the end of a growing file
```

`W` turns watching on and off, `F` follows the end, and `R` renders again at once.
If typesetting fails, the last good view stays and the status line shows the error.
