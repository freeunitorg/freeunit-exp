//! Pure logic of the control center component.
//!
//! Nothing here touches WASI, so `cargo test` runs it on the host.

/// The largest state file the component serves, in bytes.  A bigger file is
/// refused without being read.
pub const MAX_STATE_BYTES: u64 = 256 * 1024;

/// The state file when `WASM_CONTROL_STATE` is not set.
pub const DEFAULT_STATE_PATH: &str = "/srv/control/state/state.json";

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Route {
    Index,
    Script,
    Style,
    State,
    NotFound,
}

/// Match the request target with a route.  The match is exact: the path is
/// not decoded, no trailing slash is removed and no `..` is resolved, so
/// any other spelling is `NotFound`.
pub fn route(target: &str) -> Route {
    let path = target.split('?').next().unwrap_or("");

    match path {
        "/" => Route::Index,
        "/app.js" => Route::Script,
        "/app.css" => Route::Style,
        "/state.json" => Route::State,
        _ => Route::NotFound,
    }
}

/// The entity tag of a state file: its size and modification time.
pub fn state_etag(size: u64, mtime_nanos: u128) -> String {
    format!("\"{size:x}-{mtime_nanos:x}\"")
}

/// The entity tag of a compiled-in asset: its name and a hash of its bytes
/// (FNV-1a, 64 bit; a change detector, not a security hash).  It changes
/// when the asset changes, with no version bump.
pub fn asset_etag(name: &str, bytes: &[u8]) -> String {
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;

    for byte in bytes {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }

    format!("\"{name}-{hash:016x}\"")
}

/// Does an `If-None-Match` value match this entity tag?  Handles `*`, a
/// list, and the weak prefix `W/`.
pub fn etag_matches(header: &str, etag: &str) -> bool {
    header.split(',').map(str::trim).any(|candidate| {
        candidate == "*" || candidate.strip_prefix("W/").unwrap_or(candidate) == etag
    })
}

/// A cheap check that the bytes are a JSON object: after white space is
/// trimmed, they start with `{` and end with `}`.  The component does not
/// parse JSON; the writer of the file is responsible for its content.
pub fn looks_like_object(bytes: &[u8]) -> bool {
    let trimmed = bytes.trim_ascii();

    trimmed.len() >= 2 && trimmed[0] == b'{' && trimmed[trimmed.len() - 1] == b'}'
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn routes_are_exact() {
        assert_eq!(route("/"), Route::Index);
        assert_eq!(route("/?x=1"), Route::Index);
        assert_eq!(route("/app.js"), Route::Script);
        assert_eq!(route("/app.css"), Route::Style);
        assert_eq!(route("/state.json"), Route::State);
        assert_eq!(route("/state.json?t=1"), Route::State);
    }

    #[test]
    fn other_spellings_are_not_found() {
        for target in [
            "",
            "//",
            "//state.json",
            "/state.json/",
            "/state.json/..",
            "/../state.json",
            "/%73tate.json",
            "/STATE.JSON",
            "/state.json%00",
            "/app.js/",
            "/static/app.js",
            "state.json",
        ] {
            assert_eq!(route(target), Route::NotFound, "{target:?}");
        }
    }

    #[test]
    fn state_etag_has_size_and_time() {
        assert_eq!(state_etag(255, 4096), "\"ff-1000\"");
        assert_ne!(state_etag(1, 1), state_etag(1, 2));
        assert_ne!(state_etag(1, 1), state_etag(2, 1));
    }

    #[test]
    fn etag_match_rules() {
        let tag = "\"ff-1000\"";

        assert!(etag_matches(tag, tag));
        assert!(etag_matches("*", tag));
        assert!(etag_matches("W/\"ff-1000\"", tag));
        assert!(etag_matches("\"a\", \"ff-1000\" ,\"b\"", tag));
        assert!(!etag_matches("\"ff-1001\"", tag));
        assert!(!etag_matches("", tag));
        assert!(!etag_matches("ff-1000", tag), "an unquoted tag is not a tag");
    }

    #[test]
    fn asset_etag_changes_with_content_and_name() {
        assert_eq!(asset_etag("app.js", b"a"), asset_etag("app.js", b"a"));
        assert_ne!(asset_etag("app.js", b"a"), asset_etag("app.js", b"b"));
        assert_ne!(asset_etag("app.js", b"a"), asset_etag("app.css", b"a"));
    }

    #[test]
    fn object_check() {
        assert!(looks_like_object(b"{}"));
        assert!(looks_like_object(b" \n{\"a\":1}\n"));
        assert!(!looks_like_object(b""));
        assert!(!looks_like_object(b"{"));
        assert!(!looks_like_object(b"[1]"));
        assert!(!looks_like_object(b"<html></html>"));
        assert!(!looks_like_object(b"null"));
    }
}
