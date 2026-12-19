//! The wasi:http glue of the control center component (WASI only).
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

use std::fs;
use std::io::Read;
use std::time::UNIX_EPOCH;

use crate::logic::{
    asset_etag, etag_matches, looks_like_object, route, state_etag, Route,
    DEFAULT_STATE_PATH, MAX_STATE_BYTES,
};
use wasi::http::types::{
    Fields, IncomingRequest, Method, OutgoingBody, OutgoingResponse, ResponseOutparam,
};

const INDEX_HTML: &str = include_str!("../../assets/index.html");
const APP_JS: &str = include_str!("../../assets/app.js");
const APP_CSS: &str = include_str!("../../assets/app.css");


/// Sent with every reply.  The page has no inline script or style, so the
/// policy allows nothing but files from the same origin.
const SECURITY_HEADERS: [(&str, &str); 4] = [
    (
        "Content-Security-Policy",
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; \
         base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-cache"),
];

struct Reply {
    status: u16,
    ctype: &'static str,
    etag: Option<String>,
    allow: Option<&'static str>,
    body: Vec<u8>,
}

impl Reply {
    fn new(status: u16, ctype: &'static str, body: Vec<u8>) -> Reply {
        Reply { status, ctype, etag: None, allow: None, body }
    }

    fn error(status: u16, message: &str) -> Reply {
        let body = format!("{{\"error\":\"{message}\"}}\n").into_bytes();
        Reply::new(status, "application/json", body)
    }

    fn not_modified(etag: String) -> Reply {
        Reply { status: 304, ctype: "", etag: Some(etag), allow: None, body: Vec::new() }
    }
}

struct Component;

wasi::http::proxy::export!(Component);

impl wasi::exports::http::incoming_handler::Guest for Component {
    fn handle(request: IncomingRequest, out: ResponseOutparam) {
        let method = request.method();
        let head = matches!(method, Method::Head);

        if !head && !matches!(method, Method::Get) {
            let mut reply = Reply::error(405, "method not allowed");
            reply.allow = Some("GET, HEAD");
            return send(out, reply, false);
        }

        let target = request.path_with_query().unwrap_or_else(|| "/".into());
        let none_match = if_none_match(&request);
        let none_match = none_match.as_deref();

        let reply = match route(&target) {
            Route::Index => asset("index.html", "text/html; charset=utf-8", INDEX_HTML, none_match),
            Route::Script => asset("app.js", "text/javascript; charset=utf-8", APP_JS, none_match),
            Route::Style => asset("app.css", "text/css; charset=utf-8", APP_CSS, none_match),
            Route::State => state(none_match),
            Route::NotFound => Reply::error(404, "not found"),
        };

        send(out, reply, head);
    }
}

/// All `If-None-Match` lines, joined as one list (RFC 9110, section 5.3).
fn if_none_match(request: &IncomingRequest) -> Option<String> {
    let values = request.headers().get(&"if-none-match".to_string());

    if values.is_empty() {
        return None;
    }

    let lines: Vec<String> = values
        .iter()
        .map(|value| String::from_utf8_lossy(value).into_owned())
        .collect();

    Some(lines.join(", "))
}

fn asset(name: &str, ctype: &'static str, text: &'static str, none_match: Option<&str>) -> Reply {
    let etag = asset_etag(name, text.as_bytes());

    if none_match.is_some_and(|header| etag_matches(header, &etag)) {
        return Reply::not_modified(etag);
    }

    let mut reply = Reply::new(200, ctype, text.as_bytes().to_vec());
    reply.etag = Some(etag);
    reply
}

fn state(none_match: Option<&str>) -> Reply {
    let path = std::env::var("WASM_CONTROL_STATE").unwrap_or_else(|_| DEFAULT_STATE_PATH.into());

    // Open first and take the size and the time from the open file, so the
    // tag and the bytes come from the same file even if it is replaced.
    let mut file = match fs::File::open(&path) {
        Ok(file) => file,
        Err(_) => return Reply::error(503, "state unavailable"),
    };

    let meta = match file.metadata() {
        Ok(meta) if meta.is_file() => meta,
        _ => return Reply::error(503, "state unavailable"),
    };

    if meta.len() > MAX_STATE_BYTES {
        return Reply::error(503, "state too large");
    }

    let nanos = meta
        .modified()
        .ok()
        .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
        .map_or(0, |elapsed| elapsed.as_nanos());
    let etag = state_etag(meta.len(), nanos);

    if none_match.is_some_and(|header| etag_matches(header, &etag)) {
        return Reply::not_modified(etag);
    }

    // The file can grow between the check above and the read: read at most
    // one byte more than the limit.
    let mut bytes = Vec::new();
    let read = (&mut file)
        .take(MAX_STATE_BYTES + 1)
        .read_to_end(&mut bytes);

    if read.is_err() {
        return Reply::error(503, "state unavailable");
    }

    if bytes.len() as u64 > MAX_STATE_BYTES {
        return Reply::error(503, "state too large");
    }

    if !looks_like_object(&bytes) {
        return Reply::error(503, "state invalid");
    }

    let mut reply = Reply::new(200, "application/json", bytes);
    reply.etag = Some(etag);
    reply
}

fn set(headers: &Fields, name: &str, value: &str) {
    let _ = headers.set(&name.to_string(), &[value.as_bytes().to_vec()]);
}

fn send(out: ResponseOutparam, reply: Reply, head: bool) {
    let headers = Fields::new();

    for (name, value) in SECURITY_HEADERS {
        set(&headers, name, value);
    }

    if reply.status != 304 {
        set(&headers, "Content-Type", reply.ctype);
    }

    if let Some(etag) = &reply.etag {
        set(&headers, "ETag", etag);
    }

    if let Some(allow) = reply.allow {
        set(&headers, "Allow", allow);
    }

    // A reply without a body (304, or the answer to HEAD) carries no
    // Content-Length: the host checks that the body is as long as declared.
    let with_body = reply.status != 304 && !head;

    if with_body {
        set(&headers, "Content-Length", &reply.body.len().to_string());
    }

    let response = OutgoingResponse::new(headers);
    let _ = response.set_status_code(reply.status);
    let body = response.body().unwrap();
    ResponseOutparam::set(out, Ok(response));

    if with_body {
        let writer = body.write().unwrap();

        for chunk in reply.body.chunks(4096) {
            let _ = writer.blocking_write_and_flush(chunk);
        }

        drop(writer);
    }

    let _ = OutgoingBody::finish(body, None);
}
