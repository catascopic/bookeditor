# Working rules

- Do all work on the `dev` branch, never directly on `main`. Create it from `main` if it doesn't exist.
- After each completed change, commit it with a short descriptive message. Don't leave work uncommitted at the end of a turn.
- Never push, and never merge into `main`, unless asked.

# Running

`python app.py [chapters-folder] [--port N]` starts the editor at http://127.0.0.1:8765. It restarts itself when a `.py` file changes.

# Tests

`python -m unittest` (or `pytest`) from the project folder. `tests/sample.html` holds one of every block shape; keep it in step with the format described at the top of `bookdoc.py`. The RTF round-trip tests need the separate rtfparser project (see `rtfimport.py`) and are skipped without it. Two of them are marked expected failures for known bugs; remove the marker when fixing one.

The editor's own reading and writing (`editor.js`) isn't covered by these: to check it, open `tests/sample.html` in the editor (on a scratch folder holding its pictures), save, and compare `bookdoc.parse_html` of the saved file with that of the sample.
