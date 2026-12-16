//! Path matching benchmark component for freeunit-exp#173.
//!
//! Environment:
//!   ROUTES=N       paths /p/0 .. /p/N-1 in the table
//!   MATCH=none     return 200 "ok" without matching
//!   MATCH=table    match the path in a std HashMap<String, usize>
//!
//! The table is built from ROUTES on every request in both modes because
//! FreeUnit instantiates a new component instance for every request.
//! Missing or invalid ROUTES/MATCH values return 500 so a mis-set harness
//! environment cannot pass as a measurement.

use std::collections::HashMap;
use std::env;

use wasi::http::types::{
    Fields, IncomingRequest, OutgoingBody, OutgoingResponse, ResponseOutparam,
};

wasi::http::proxy::export!(Component);

struct Component;

const NOT_FOUND: &[u8] = b"<!DOCTYPE html><title>Error 404</title><p>Error 404.\r\n";
const SERVER_ERROR: &[u8] = b"<!DOCTYPE html><title>Error 500</title><p>Error 500.\r\n";
const MAX_ROUTES: usize = 100_000;

impl wasi::exports::http::incoming_handler::Guest for Component {
    fn handle(request: IncomingRequest, response_out: ResponseOutparam) {
        let target = request
            .path_with_query()
            .unwrap_or_else(|| "/".to_string());
        let path = target.split_once('?').map(|(p, _)| p).unwrap_or(&target);

        let routes = match env::var("ROUTES").ok().and_then(|v| v.parse::<usize>().ok()) {
            Some(n) if n <= MAX_ROUTES => n,
            _ => {
                respond(response_out, 500, "text/html", SERVER_ERROR);
                return;
            }
        };
        let mode = match env::var("MATCH") {
            Ok(v) if v == "none" || v == "table" => v,
            _ => {
                respond(response_out, 500, "text/html", SERVER_ERROR);
                return;
            }
        };

        let mut table: HashMap<String, usize> = HashMap::with_capacity(routes);
        for i in 0..routes {
            table.insert(format!("/p/{i}"), i);
        }

        if mode == "table" {
            if table.contains_key(path) {
                respond(response_out, 200, "text/plain", b"ok");
            } else {
                respond(response_out, 404, "text/html", NOT_FOUND);
            }
        } else {
            respond(response_out, 200, "text/plain", b"ok");
        }
    }
}

fn respond(out: ResponseOutparam, status: u16, content_type: &str, body: &[u8]) {
    let hdrs = Fields::new();
    let _ = hdrs.set(
        &"Content-Type".to_string(),
        &[content_type.as_bytes().to_vec()],
    );
    let _ = hdrs.set(
        &"Content-Length".to_string(),
        &[body.len().to_string().into_bytes()],
    );
    let resp = OutgoingResponse::new(hdrs);
    let _ = resp.set_status_code(status);
    let body_out = resp.body().ok();
    let _ = ResponseOutparam::set(out, Ok(resp));
    if let Some(ob) = body_out {
        if let Ok(w) = ob.write() {
            for chunk in body.chunks(4096) {
                let _ = w.blocking_write_and_flush(chunk);
            }
        }
        let _ = OutgoingBody::finish(ob, None);
    }
}
