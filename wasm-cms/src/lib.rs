//! Minimal CMS prototype: one wasi:http component.
//!
//! Routes:
//!   GET  /                 list of articles (HTML)
//!   GET  /article/<id>     one article (HTML)
//!   POST /article          add an article from a form (title, body), then 303 to it
//!   GET  /api/articles     all articles (JSON)
//!
//! Storage: one text file in a directory that the host preopens
//! (FreeUnit "access": {"filesystem": [...]}). The path comes from the
//! WASM_CMS_DATA environment variable, default /srv/wasm-cms/data.
//! FreeUnit makes a new instance for each request, so nothing is kept in
//! memory between requests.

use std::fs::{self, OpenOptions};
use std::io::{self, Write};

use wasi::http::types::{
    Fields, IncomingRequest, Method, OutgoingBody, OutgoingResponse, ResponseOutparam,
};

wasi::http::proxy::export!(Component);

struct Component;

struct Article {
    id: usize,
    created: u64,
    title: String,
    body: String,
}

impl wasi::exports::http::incoming_handler::Guest for Component {
    fn handle(request: IncomingRequest, out: ResponseOutparam) {
        let path = request.path_with_query().unwrap_or_else(|| "/".into());
        let path = path.split('?').next().unwrap_or("/").to_string();
        let method = request.method();

        let (status, ctype, extra, body) = match (&method, path.as_str()) {
            (Method::Get, "/") => (200, "text/html; charset=utf-8", None, page_list()),
            (Method::Get, "/api/articles") => (200, "application/json", None, api_list()),
            (Method::Post, "/article") => match add_article(request) {
                Ok(id) => (303, "text/plain", Some(format!("/article/{id}")), String::new()),
                Err(e) => (400, "text/plain", None, e),
            },
            (Method::Get, p) if p.starts_with("/article/") => {
                match p["/article/".len()..].parse::<usize>().ok().and_then(find) {
                    Some(a) => (200, "text/html; charset=utf-8", None, page_article(&a)),
                    None => (404, "text/plain", None, "not found\n".into()),
                }
            }
            _ => (404, "text/plain", None, "not found\n".into()),
        };
        respond(out, status, ctype, extra, body);
    }
}

fn data_file() -> String {
    let dir = std::env::var("WASM_CMS_DATA").unwrap_or_else(|_| "/srv/wasm-cms/data".into());
    format!("{dir}/articles.tsv")
}

fn now() -> u64 {
    let t = wasi::clocks::wall_clock::now();
    t.seconds
}

/// One article per line: id TAB created TAB title TAB body (tabs and
/// newlines in fields are escaped).
fn load() -> Vec<Article> {
    // Read bytes: a half-written character must not empty the whole list.
    let data = fs::read(data_file()).unwrap_or_default();
    // A line without its newline is still being written: skip it.
    String::from_utf8_lossy(&data)
        .split_inclusive('\n')
        .filter_map(|l| {
            let l = l.strip_suffix('\n')?;
            let mut f = l.splitn(4, '\t');
            Some(Article {
                id: f.next()?.parse().ok()?,
                created: f.next()?.parse().ok()?,
                title: unescape(f.next()?),
                body: unescape(f.next()?),
            })
        })
        .collect()
}

fn find(id: usize) -> Option<Article> {
    load().into_iter().find(|a| a.id == id)
}

fn add_article(request: IncomingRequest) -> Result<usize, String> {
    let raw = read_body(request, 64 * 1024)?;
    let form = parse_form(&raw);
    let get = |k: &str| form.iter().find(|(n, _)| n == k).map(|(_, v)| v.trim().to_string());
    let title = get("title").filter(|t| !t.is_empty()).ok_or("title is empty\n")?;
    let body = get("body").unwrap_or_default();
    with_lock(|| {
        let id = load().iter().map(|a| a.id).max().unwrap_or(0) + 1;
        let line = format!("{id}\t{}\t{}\t{}\n", now(), escape(&title), escape(&body));
        let mut file = OpenOptions::new().create(true).append(true).open(data_file())?;
        // Cut off half a line that a stopped writer left.
        let data = fs::read(data_file())?;
        let end = data.iter().rposition(|&c| c == b'\n').map_or(0, |i| i + 1);
        if end < data.len() {
            file.set_len(end as u64)?;
        }
        file.write_all(line.as_bytes())?;
        Ok(id)
    })
    .map_err(|e| format!("cannot write {}: {e}\n", data_file()))
}

/// Run `f` as the only writer. WASI has no file lock, so the lock is a file
/// that only one request can create. A writer that is stopped while it holds
/// the lock leaves the file: remove it by hand.
fn with_lock<T>(f: impl FnOnce() -> io::Result<T>) -> io::Result<T> {
    let lock = format!("{}.lock", data_file());
    let mut tries = 0;
    while let Err(e) = OpenOptions::new().write(true).create_new(true).open(&lock) {
        if e.kind() != io::ErrorKind::AlreadyExists || tries == 5000 {
            let msg = format!("lock {lock}: {e}");
            return Err(io::Error::new(e.kind(), msg));
        }
        tries += 1;
        wasi::clocks::monotonic_clock::subscribe_duration(1_000_000).block();
    }
    let res = f();
    let _ = fs::remove_file(&lock);
    res
}

fn read_body(request: IncomingRequest, max: usize) -> Result<Vec<u8>, String> {
    let body = request.consume().map_err(|_| "no body\n")?;
    let stream = body.stream().map_err(|_| "no body stream\n")?;
    let mut buf = Vec::new();
    loop {
        match stream.blocking_read(8192) {
            Ok(chunk) if chunk.is_empty() => {}
            Ok(chunk) => {
                buf.extend_from_slice(&chunk);
                if buf.len() > max {
                    return Err("body too large\n".into());
                }
            }
            Err(_) => break, // closed
        }
    }
    Ok(buf)
}

fn parse_form(raw: &[u8]) -> Vec<(String, String)> {
    String::from_utf8_lossy(raw)
        .split('&')
        .filter_map(|kv| {
            let (k, v) = kv.split_once('=')?;
            Some((url_decode(k), url_decode(v)))
        })
        .collect()
}

fn url_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'+' => out.push(b' '),
            b'%' if i + 2 < b.len() => {
                let hex = std::str::from_utf8(&b[i + 1..i + 3]).unwrap_or("");
                match u8::from_str_radix(hex, 16) {
                    Ok(v) => {
                        out.push(v);
                        i += 2;
                    }
                    Err(_) => out.push(b'%'),
                }
            }
            c => out.push(c),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn escape(s: &str) -> String {
    s.replace('\\', "\\\\").replace('\t', "\\t").replace('\r', "").replace('\n', "\\n")
}

fn unescape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut it = s.chars();
    while let Some(c) = it.next() {
        if c == '\\' {
            match it.next() {
                Some('t') => out.push('\t'),
                Some('n') => out.push('\n'),
                Some(o) => out.push(o),
                None => {}
            }
        } else {
            out.push(c);
        }
    }
    out
}

fn html(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn json(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn layout(title: &str, content: &str) -> String {
    format!(
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>{}</title></head>\
         <body><p><a href=\"/\">Articles</a></p>{content}</body></html>\n",
        html(title)
    )
}

fn page_list() -> String {
    let mut items = String::new();
    for a in load().iter().rev() {
        items.push_str(&format!("<li><a href=\"/article/{}\">{}</a></li>", a.id, html(&a.title)));
    }
    let form = "<h2>Add</h2><form method=\"post\" action=\"/article\">\
        <p><input name=\"title\" placeholder=\"Title\" required></p>\
        <p><textarea name=\"body\" placeholder=\"Body\"></textarea></p>\
        <p><button>Save</button></p></form>";
    layout("Articles", &format!("<h1>Articles</h1><ul>{items}</ul>{form}"))
}

fn page_article(a: &Article) -> String {
    let body = html(&a.body).replace('\n', "<br>");
    layout(&a.title, &format!("<h1>{}</h1><p>{body}</p><p><small>created {}</small></p>", html(&a.title), a.created))
}

fn api_list() -> String {
    let items: Vec<String> = load()
        .iter()
        .map(|a| {
            format!(
                "{{\"id\":{},\"created\":{},\"title\":{},\"body\":{}}}",
                a.id, a.created, json(&a.title), json(&a.body)
            )
        })
        .collect();
    format!("[{}]\n", items.join(","))
}

fn respond(out: ResponseOutparam, status: u16, ctype: &str, location: Option<String>, body: String) {
    let hdrs = Fields::new();
    let _ = hdrs.set(&"Content-Type".to_string(), &[ctype.as_bytes().to_vec()]);
    let _ = hdrs.set(&"Content-Length".to_string(), &[body.len().to_string().into_bytes()]);
    if let Some(l) = location {
        let _ = hdrs.set(&"Location".to_string(), &[l.into_bytes()]);
    }
    let resp = OutgoingResponse::new(hdrs);
    let _ = resp.set_status_code(status);
    let ob = resp.body().unwrap();
    ResponseOutparam::set(out, Ok(resp));
    let w = ob.write().unwrap();
    for chunk in body.as_bytes().chunks(4096) {
        let _ = w.blocking_write_and_flush(chunk);
    }
    drop(w);
    let _ = OutgoingBody::finish(ob, None);
}
