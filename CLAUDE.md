# Working rules

- Do all work on the `dev` branch, never directly on `main`. Create it from `main` if it doesn't exist.
- After each completed change, commit it with a short descriptive message. Don't leave work uncommitted at the end of a turn.
- Never push, and never merge into `main`, unless asked.

# Running

`python app.py [documents-folder] [--port N]` starts the editor at http://127.0.0.1:8765. It restarts itself when a `.py` file changes.

# Tests

`python -m unittest` (or `pytest`) from the project folder. `tests/sample.html` holds one of every block shape as the editor sends it, and `tests/sample.xml` the same document as it is saved; keep them in step with the formats described at the top of `bookdoc/format.py` (the editor's HTML) and `bookdoc/xmlformat.py` (the saved XML, the master copy). The RTF round-trip tests need the separate rtfparser project (see `rtfimport.py`) and are skipped without it.

The editor itself (`static/editor/`, one module per part, entered from `main.js`) has a browser smoke test: run `python tests/browser/serve.py` (or start `editor-smoke-test` from `.claude/launch.json`), then open http://127.0.0.1:8766/?smoke. It works every part of the editor through the page on a fresh copy of the sample and compares what it sees with `tests/browser/expected.json`; the result shows on the page and as `window.smokeResult`. After a change that is meant to alter what the editor does, check the differences it lists, then load `?smoke&record` and commit the new `expected.json`. When adding a feature to the editor, add a step for it to `tests/browser/smoke.js`.
