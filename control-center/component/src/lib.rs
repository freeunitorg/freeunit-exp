//! Read-only control center page: one wasi:http component.
//!
//! Routes (GET and HEAD only; any other method gets 405):
//!   /            the page
//!   /app.js      its script
//!   /app.css     its style
//!   /state.json  the bytes of the state file, at most 256 KiB
//!
//! The state file is named by the environment variable WASM_CONTROL_STATE,
//! default /srv/control/state/state.json.  Another program writes it
//! (write to a new file, then rename it).  The component only reads it.
//! FreeUnit makes a new instance for each request, so nothing is kept in
//! memory between requests.

pub mod logic;

// The glue needs the WASI interfaces, so the host build (cargo test) has
// only the logic module.
#[cfg(target_os = "wasi")]
mod component;
