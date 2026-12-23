//! Minimal CMS prototype: one wasi:http component.
//!
//! Routes:
//!   GET  /                 list of articles (HTML)
//!   GET  /article/<id>     one article (HTML)
//!   POST /article          add an article from a form (title, body), then 303 to it
//!   GET  /api/articles     all articles (JSON)
//!
//! Storage: a SQLite database, cms.db, in a directory that the host
//! preopens (FreeUnit "access": {"filesystem": [...]}). The path comes from
//! the WASM_CMS_DATA environment variable, default /srv/wasm-cms/data.
//! FreeUnit makes a new instance for each request, so nothing is kept in
//! memory between requests.

use std::fs;
use std::time::Duration;

use rusqlite::{Connection, OpenFlags, OptionalExtension, Row};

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

        let res: rusqlite::Result<_> = (|| Ok(match (&method, path.as_str()) {
            (Method::Get, "/") => (200, "text/html; charset=utf-8", None, published(LIST_HTML, page_list)?),
            (Method::Get, "/api/articles") => (200, "application/json", None, published(LIST_JSON, api_list)?),
            (Method::Post, "/article") => match add_article(request) {
                Ok(id) => (303, "text/plain", Some(format!("/article/{id}")), String::new()),
                Err((status, e)) => (status, "text/plain", None, e),
            },
            (Method::Get, p) if p.starts_with("/article/") => {
                match p["/article/".len()..].parse::<usize>().ok().map(article_page).transpose()?.flatten() {
                    Some(page) => (200, "text/html; charset=utf-8", None, page),
                    None => (404, "text/plain", None, "not found\n".into()),
                }
            }
            _ => (404, "text/plain", None, "not found\n".into()),
        }))();
        let (status, ctype, extra, body) =
            res.unwrap_or_else(|e| (500, "text/plain", None, format!("database: {e}\n")));
        respond(out, status, ctype, extra, body);
    }
}

fn data_dir() -> String {
    std::env::var("WASM_CMS_DATA").unwrap_or_else(|_| "/srv/wasm-cms/data".into())
}

/// Open the database. The "unix-dotfile" VFS locks with a directory,
/// cms.db.lock: WASI has no file lock. The lock is exclusive for readers too.
/// A request that is stopped while it holds the lock leaves the directory:
/// remove it by hand.
fn db() -> rusqlite::Result<Connection> {
    let path = format!("{}/cms.db", data_dir());
    // Only a new database needs the table: asking for it on every request
    // takes the lock once more.
    let new = fs::metadata(&path).map_or(true, |m| m.len() == 0);
    let db = Connection::open_with_flags_and_vfs(path, OpenFlags::default(), c"unix-dotfile")?;
    db.busy_timeout(Duration::from_secs(5))?;
    if new {
        db.execute_batch(SCHEMA)?;
    }
    Ok(db)
}

const SCHEMA: &str = "CREATE TABLE IF NOT EXISTS article \
                      (id INTEGER PRIMARY KEY, created INTEGER, title TEXT, body TEXT)";

const LIST_HTML: &str = "list.html";
const LIST_JSON: &str = "list.json";

type Render = fn(&[Article]) -> String;

/// A list page as the last writer left it. Reading a file takes no database
/// lock, so requests for a list do not wait for each other.
fn published(name: &str, render: Render) -> rusqlite::Result<String> {
    match fs::read_to_string(format!("{}/{name}", data_dir())) {
        Ok(page) => Ok(page),
        Err(_) => Ok(render(&load(&db()?)?)),
    }
}

fn article_file(id: usize) -> String {
    format!("article-{id}.html")
}

/// An article page, from the file of the writer or else from the database.
fn article_page(id: usize) -> rusqlite::Result<Option<String>> {
    match fs::read_to_string(format!("{}/{}", data_dir(), article_file(id))) {
        Ok(page) => Ok(Some(page)),
        Err(_) => Ok(find(id)?.map(|a| page_article(&a))),
    }
}

/// Save a page. A rename replaces the file at once: a reader never sees half
/// of it.
fn save(name: &str, page: String) {
    let path = format!("{}/{name}", data_dir());
    let tmp = format!("{path}.tmp");
    if fs::write(&tmp, page).and_then(|()| fs::rename(&tmp, &path)).is_err() {
        // No page is better than an old one: readers then ask the database.
        let _ = fs::remove_file(&path);
    }
}

/// Save the page of the new article and write the list pages again. The transaction holds the lock, so two writers
/// cannot leave an older page over a newer one.
fn publish(db: &Connection, id: usize) -> rusqlite::Result<()> {
    db.execute_batch("BEGIN IMMEDIATE")?;
    let articles = load(db)?;
    let pages: [(&str, Render); 2] = [(LIST_HTML, page_list), (LIST_JSON, api_list)];
    for (name, render) in pages {
        save(name, render(&articles));
    }
    if let Some(a) = articles.iter().find(|a| a.id == id) {
        save(&article_file(id), page_article(a));
    }
    db.execute_batch("COMMIT")
}

fn now() -> u64 {
    let t = wasi::clocks::wall_clock::now();
    t.seconds
}

fn article(row: &Row) -> rusqlite::Result<Article> {
    Ok(Article {
        id: row.get::<_, i64>(0)? as usize,
        created: row.get::<_, i64>(1)? as u64,
        title: row.get(2)?,
        body: row.get(3)?,
    })
}

fn load(db: &Connection) -> rusqlite::Result<Vec<Article>> {
    db.prepare("SELECT id, created, title, body FROM article ORDER BY id")?
        .query_map((), article)?
        .collect()
}

fn find(id: usize) -> rusqlite::Result<Option<Article>> {
    db()?
        .query_row(
            "SELECT id, created, title, body FROM article WHERE id = ?1",
            [id as i64],
            article,
        )
        .optional()
}

/// The error is the HTTP status and the text of the answer.
fn add_article(request: IncomingRequest) -> Result<usize, (u16, String)> {
    let raw = read_body(request, 64 * 1024).map_err(|e| (400, e))?;
    let form = parse_form(&raw);
    let get = |k: &str| form.iter().find(|(n, _)| n == k).map(|(_, v)| v.trim().to_string());
    let title = get("title").filter(|t| !t.is_empty()).ok_or((400, "title is empty\n".into()))?;
    let body = get("body").unwrap_or_default().replace('\r', "");
    let insert = || -> rusqlite::Result<usize> {
        let db = db()?;
        // A file without the table is not new, so db() does not create it.
        db.execute_batch(SCHEMA)?;
        db.execute(
            "INSERT INTO article (created, title, body) VALUES (?1, ?2, ?3)",
            (now() as i64, &title, &body),
        )?;
        let id = db.last_insert_rowid() as usize;
        // The article is stored. If the pages cannot be written again, remove
        // them, so that readers see it.
        if publish(&db, id).is_err() {
            let _ = fs::remove_file(format!("{}/{LIST_HTML}", data_dir()));
            let _ = fs::remove_file(format!("{}/{LIST_JSON}", data_dir()));
        }
        Ok(id)
    };
    insert().map_err(|e| (500, format!("database: {e}\n")))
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

fn page_list(articles: &[Article]) -> String {
    let mut items = String::new();
    for a in articles.iter().rev() {
        items.push_str(&format!("<li><a href=\"/article/{}\">{}</a></li>", a.id, html(&a.title)));
    }
    let form = "<h2>Add</h2><form method=\"post\" action=\"/article\">\
        <p><input name=\"title\" placeholder=\"Title\" required></p>\
        <p><textarea name=\"body\" placeholder=\"Body\"></textarea></p>\
        <p><button>Save</button></p></form>";
    layout("Articles", &format!("<h1>Articles</h1><ul>{items}</ul>{form}"))
}

/// The name in a body line `[[block:name]]`: a-z, 0-9 and "-", 1 to 32 bytes.
fn block_name(line: &str) -> Option<&str> {
    let name = line.trim().strip_prefix("[[block:")?.strip_suffix("]]")?;
    let ok = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-';
    ((1..=32).contains(&name.len()) && name.bytes().all(ok)).then_some(name)
}

/// The most frames that one article shows. Further lines stay text.
const MAX_BLOCKS: usize = 5;

/// The body as HTML. A block is another application at /blocks/<name>, which
/// the server routes. It gets the article id and the number of words, and the
/// sandbox keeps its scripts away from the page.
fn body_html(a: &Article) -> String {
    // The first lines that name a block become frames; all others are text,
    // and `words` counts the text.
    let mut blocks = 0;
    let lines: Vec<(Option<&str>, &str)> = a
        .body
        .split('\n')
        .map(|line| {
            let name = block_name(line).filter(|_| blocks < MAX_BLOCKS);
            blocks += usize::from(name.is_some());
            (name, line)
        })
        .collect();
    let words: usize = lines
        .iter()
        .filter(|(name, _)| name.is_none())
        .map(|(_, line)| line.split_whitespace().count())
        .sum();
    let lines: Vec<String> = lines
        .into_iter()
        .map(|(name, line)| match name {
            Some(name) => format!(
                "<iframe src=\"/blocks/{name}?article={}&amp;words={words}\" title=\"{name}\" \
                 sandbox=\"allow-scripts\" style=\"width:100%;border:0\"></iframe>",
                a.id
            ),
            None => html(line),
        })
        .collect();
    lines.join("<br>")
}

fn page_article(a: &Article) -> String {
    let body = body_html(a);
    layout(&a.title, &format!("<h1>{}</h1><p>{body}</p><p><small>created {}</small></p>", html(&a.title), a.created))
}

fn api_list(articles: &[Article]) -> String {
    let items: Vec<String> = articles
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
