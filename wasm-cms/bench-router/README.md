# bench-router

A small `wasi:http` component for freeunit-exp#173. It compares FreeUnit
`routes` path selection against path matching in Rust.

Environment:

| variable | meaning |
|---|---|
| `ROUTES=N` | build a table of `/p/0` through `/p/N-1` |
| `MATCH=none` | return `200` with body `ok`, without a table lookup |
| `MATCH=table` | look up the path in a `std::collections::HashMap<String, usize>`; return `200` `ok` or `404` with the same 54-byte body and `text/html` type as the FreeUnit error page |

A missing or invalid `ROUTES` or `MATCH` value returns `500` with the 54-byte FreeUnit error body. `ROUTES` above 100000 is refused with `500`.

The table is built on every request in both modes, because FreeUnit creates a
new component instance for each request.

## Build

```sh
rustup target add wasm32-wasip2
cargo build --release --target wasm32-wasip2 --locked
```
