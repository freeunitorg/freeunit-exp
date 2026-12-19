# Component variant

One `wasi:http` component (WASI 0.2, Rust). It keeps nothing in memory (FreeUnit
makes a new instance for each request) and has no dependency but the `wasi`
crate. The logic (`src/logic.rs`) has no WASI import, so `cargo test` runs it on
the host.

The contract is in [../README.md](../README.md). In addition to the core
profile, the component:

- answers `405` with `Allow: GET, HEAD` for any other method;
- matches the path exactly (no decoding, no `..`);
- serves `/state.json` only when it is a file of at most 256 KiB that starts with
  `{` and ends with `}`; otherwise `503` with a JSON error;
- sends `ETag` from the size and the modification time in nanoseconds.

## Run under FreeUnit

```json
{
  "listeners": { "127.0.0.1:8080": { "pass": "applications/control" } },
  "applications": {
    "control": {
      "type": "wasm-wasi-component",
      "component": "/srv/control/wasm_control.wasm",
      "user": "unit-control",
      "environment": { "WASM_CONTROL_STATE": "/srv/control/state/state.json" },
      "access": { "filesystem": ["/srv/control/state"] }
    }
  }
}
```

FreeUnit opens the directory in `access.filesystem` for reading and writing. Make
the directory belong to the writer and give the application user read and search
rights only (see [../docs/access.md](../docs/access.md)).
