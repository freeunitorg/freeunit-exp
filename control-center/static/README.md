# Static variant

FreeUnit serves the page and the state file with its `share` route. There is
no application and no build. The route table is in [config.json](config.json).

## Install

1. Copy `assets/index.html`, `assets/app.js` and `assets/app.css` to a
   directory, for example `/srv/control/www`.
2. The writer replaces `state.json` in that directory by rename. The user of
   the FreeUnit router needs read and search rights only.
3. Put `config.json` in place (change the listener and the directory).

## What was checked

On a local `unitd` 1.37.3 (built with `--tests`), with the `core` profile of
`tests/`: 9 of 11 tests pass and 2 are skipped, because they belong to the
`strict` profile. No CI job runs this yet.

## Differences from the component

| Case | Static route | Component |
|---|---|---|
| State file missing | `404` | `503` with a JSON error |
| State file over 256 KiB or not a JSON object | served as it is | `503` |
| Other method | `405`, no `Allow` header (a `return` of 4xx in the router goes to its error page) | `405` with `Allow: GET, HEAD` |
| `//state.json`, `/%73tate.json`, `/state.json/..` | the router decodes and normalises the path first, so these reach a listed route | `404` |
| `ETag` | from the size and the modification time in whole seconds; a same-size rewrite in the same second can give a stale `304` | size and time in nanoseconds |
| `Content-Type` of the script | the type that FreeUnit knows for `.js` | `text/javascript` |

Because of the `ETag` rule, the writer must not rewrite the file twice in one
second with the same size. A file that changes size, or a gap of one second
between writes, is enough.
