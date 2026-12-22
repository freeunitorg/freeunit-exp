# wasm-cms

A minimal CMS prototype: one Rust `wasi:http` component. It is step 1 of
freeunit-exp#173.

| Route | Does |
|---|---|
| `GET /` | list of articles and a form |
| `GET /article/<id>` | one article |
| `POST /article` | add an article (`title`, `body`), then 303 to it |
| `GET /api/articles` | all articles as JSON |

Storage is one text file, `articles.tsv`, in the directory that
`WASM_CMS_DATA` names (default `/srv/wasm-cms/data`). The host must preopen
that directory. FreeUnit makes a new instance for each request, so the
component keeps nothing in memory. SQLite comes in step 2.

WASI has no file lock, so a writer first creates `articles.tsv.lock`. If a
writer is stopped while it holds the lock, `POST` fails after about 5 seconds
or more, until you remove the file.

## Build

```sh
rustup target add wasm32-wasip2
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
