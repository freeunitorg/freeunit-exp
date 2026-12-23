# wasm-cms

A minimal CMS prototype: one Rust `wasi:http` component. It is step 1 of
freeunit-exp#173.

| Route | Does |
|---|---|
| `GET /` | list of articles and a form |
| `GET /article/<id>` | one article |
| `POST /article` | add an article (`title`, `body`), then 303 to it |
| `GET /api/articles` | all articles as JSON |

Storage is a SQLite database, `cms.db`, in the directory that
`WASM_CMS_DATA` names (default `/srv/wasm-cms/data`). The directory must
exist, and the host must preopen it. FreeUnit makes a new instance for each
request, so the component keeps nothing in memory and opens the database for
each request.

SQLite is compiled into the component. WASI has no file lock, so it uses the
`unix-dotfile` VFS, which locks with a directory, `cms.db.lock`:

- Only one request reads or writes the database at a time.
- A request that is stopped while it holds the lock leaves the directory, and
  every request that needs the database then fails until you remove it.

A request for a saved page does not take the lock. After each new article the writer
saves its page as `article-<id>.html` and the two list pages as `list.html` and
`list.json`, and `GET` requests read these files. A page without a file comes
from the database. After you change `cms.db` by hand or replace the component,
remove `*.html` and `list.json`.

SQLite is built with `USE_PREAD` (`.cargo/config.toml`). With `lseek()` and
`read()`, requests that created a database at the same time failed with
`file is not a database`: a read returned no data from a file that was 8192
bytes long.

## Blocks

A line `[[block:reading-time]]` in the body of an article shows a block at that
place. A block is its own application, in any language that FreeUnit runs. The
article page shows `/blocks/<name>?article=<id>&words=<n>` in a sandboxed
frame. The name has `a-z`, `0-9` and `-`, at most 32 characters, and one
article shows at most 5 blocks: further lines stay text. `words` counts the
words of the text, without the lines that became frames.

Route `/blocks/<name>` to the block before the CMS, one route for each block;
`uri` matches the path, so the query does not matter. A block is another
person's code on the same origin, so give its answers the `sandbox` policy too:
it then has no access to the site, also when someone opens it directly.

```json
{
  "listeners": { "*:8080": { "pass": "routes" } },
  "routes": [
    {
      "match": { "uri": "/blocks/reading-time" },
      "action": {
        "pass": "applications/reading-time",
        "response_headers": { "Content-Security-Policy": "sandbox allow-scripts" }
      }
    },
    { "action": { "pass": "applications/cms" } }
  ]
}
```

## Build

```sh
rustup target add wasm32-wasip2
# wasi-sdk compiles the bundled SQLite
export CC_wasm32_wasip2=$WASI_SDK/bin/clang AR_wasm32_wasip2=$WASI_SDK/bin/llvm-ar
export CFLAGS_wasm32_wasip2=--sysroot=$WASI_SDK/share/wasi-sysroot
cargo build --release --target wasm32-wasip2
```

## Run under FreeUnit

```json
{
  "listeners": { "*:8080": { "pass": "applications/cms" } },
  "applications": {
    "cms": {
      "type": "wasm-wasi-component",
      "component": "/srv/wasm-cms/wasm_cms.wasm",
      "access": { "filesystem": ["/srv/wasm-cms/data"] }
    }
  }
}
```

FreeUnit passes the environment of `unitd` to the component, so the default
data path is used unless `unitd` runs with `WASM_CMS_DATA` set.

## Run without FreeUnit (as in CI)

```sh
wasmtime serve -S cli=y --env WASM_CMS_DATA=/data --dir "$PWD/data::/data" \
  target/wasm32-wasip2/release/wasm_cms.wasm
```
