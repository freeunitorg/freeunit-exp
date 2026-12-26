# Logs on OpenTelemetry names: study and draft

Status: draft for discussion. No server code is changed here.
Checked on 2026-12-25 against FreeUnit `master` `65c54c8`, semantic conventions
`v1.46.0` and the logs data model in `opentelemetry-specification` (`e89c49e`).

## Recommendation

1. Take the names from OpenTelemetry. Do not invent a name that semconv has.
2. Write one flat JSON object per line, with the dotted semconv names as keys.
   Do not write OTLP/JSON from the server: it nests every record under resource
   and scope, and a collector can build that from flat lines.
3. Keep our own names under `unit.`, as the trace exporter already does.
4. Settle the field names before the `"format": "json"` shorthand is merged
   ([freeunit#196](https://github.com/freeunitorg/freeunit/pull/196)). Its names
   (`request`, `status`, `bytes_sent`, `remote_addr`, ...) are not semconv
   names, and the pull request calls them a stable interface.

Decided on 2026-12-26 by Andy: follow the standard.

## Other servers, and continuity

Read in each project's default branch on 2026-12-26.

| Server | Structured access log | Names it writes | OpenTelemetry |
|---|---|---|---|
| nginx | `escape=json` and a hand-written template | the operator's | `nginx-otel` traces only, with older names (`http.method`, `http.target`, `net.sock.peer.addr`) |
| Apache httpd | `mod_log_json`, in the development branch only | `log_id`, `vhost`, `status`, `proto`, `method`, `uri`, `srcip`, `bytes_sent`, `user`, `hdrs`, `tls` | none seen |
| Caddy | JSON by default | `request.{remote_ip, client_ip, proto, method, host, uri, headers, tls}`, `status`, `size`, `duration` (seconds) | log export over OTLP, keys kept as they are; adds `traceID`, `spanID` |
| Traefik | JSON by option | `RequestMethod`, `RequestPath`, `ClientHost`, `DownstreamStatus`, `Duration` (nanoseconds) | log export over OTLP, keys kept as they are; `trace_id`, `span_id` |
| Envoy | format set by the operator | the operator's, also in its OpenTelemetry access logger | sets trace and span id on the record |
| Tomcat | `JsonAccessLogValve` | `remoteAddr`, `method`, `path`, `query`, `statusCode`, `size`, `elapsedTime`, `protocol` | none seen |
| RoadRunner | structured log fields | `method`, `URI`, `status`, `remote_address`, `read_bytes`, `write_bytes`, `elapsed` (ms) | not checked |
| uWSGI | `json` log encoder over a template | the operator's | none seen |
| Gunicorn, Puma, Granian, PHP-FPM | text line by default | - | none seen in the log code |

No server in this list writes semconv names as keys by default, so there is no
common JSON format to stay compatible with. Continuity comes from three things:

1. **The default text line stays as it is.** It is the nginx and Apache
   "combined" layout, which log analyzers and fail2ban filters already read.
2. **JSON is opt-in, with semconv names.** Seconds for durations, as semconv
   uses (Caddy does the same).
3. **A migration table** for people who come with dashboards built on other
   names. They can also keep their old keys with an object `format`.

| semconv / ours | Apache `mod_log_json` | Caddy | Traefik | Tomcat |
|---|---|---|---|---|
| `http.request.method` | `method` | `request.method` | `RequestMethod` | `method` |
| `url.path` + `url.query` | `uri` (path) | `request.uri` | `RequestPath` | `path`, `query` |
| `http.response.status_code` | `status` | `status` | `DownstreamStatus` | `statusCode` |
| `http.response.body.size` | - (`bytes_sent` counts headers too) | `size` | `DownstreamContentSize` | `size` |
| `client.address` | `srcip` | `request.client_ip` | `ClientHost` | `remoteAddr` |
| `server.address` | `vhost` | `request.host` | `RequestHost` | - |
| `network.protocol.version` | `proto` | `request.proto` | `RequestProtocol` | `protocol` |
| `unit.request.duration` | - | `duration` | `Duration` | `elapsedTime` |

The table pairs fields by meaning. Values may still differ in form, for example
`HTTP/1.1` in `proto` against `1.1` in `network.protocol.version`.

## Where FreeUnit is today

**Traces already use semconv.** `src/otel/src/lib.rs` (`ATTR_KEYS`) sends nine
semconv attributes and two of ours, `unit.application.name` and
`unit.application.type`. Logs share nothing with it.

**Access log.** The default is a combined-style text line. An object `format`
writes JSON with keys chosen by the operator, so semconv names work today
without a code change. This was run on `65c54c8`:

```json
{"access_log": {"path": "/var/log/unit/access.log", "format": {
  "timestamp": "$time_local",
  "http.request.method": "$method",
  "url.path": "$uri",
  "url.original": "$request_uri",
  "http.response.status_code": "$status",
  "http.response.body.size": "$body_bytes_sent",
  "client.address": "$remote_addr",
  "server.address": "$host",
  "user_agent.original": "$header_user_agent",
  "unit.request.id": "$request_id",
  "unit.request.duration": "$request_time"
}}}
```

What that run shows as missing:

| Gap | Detail |
|---|---|
| Types | Every value is a JSON string. semconv types the status, sizes and ports as integers. |
| Time | `$time_local` is `25/Dec/2026:16:35:24 +0000`, not RFC 3339. |
| Query | There is no `$args`, so `url.query` cannot be written. |
| Variables | None for the scheme, protocol version, server port, client port, application name and type, or trace id. |
| Secrets | `url.original` wrote `sig=secret` as received. semconv says to redact signature keys (`sig`, `Signature`, `X-Amz-*`, `X-Goog-Signature`, `AWSAccessKeyId`). |
| Order | The keys came out in another order than in the configuration. The cause was not traced. JSON readers do not care. |

A JavaScript `format` may close some variable gaps. That was not tried.

**Error log.** Text only (`nxt_log_time_handler`, `src/nxt_log.c`):
local time without a zone, `[level]`, `pid#tid`, `*N` for a connection, then free
text. Application stdout and stderr land in the same stream as plain lines.

**Correlation.** Neither log carries the trace id, although the router has it
when tracing is on.

## The subset

[`data/otel/subset.json`](../../data/otel/subset.json) lists every name, the
signal that uses it and today's access log variable. It is meant to be read by
programs, the game included.

### Access log record (draft)

```json
{"timestamp":"2026-12-25T16:35:24.123Z","severity_text":"info","severity_number":9,
 "trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","span_id":"00f067aa0ba902b7","trace_flags":"01",
 "http.request.method":"GET","url.scheme":"https","url.path":"/index.html","url.query":"a=1&sig=REDACTED",
 "network.protocol.version":"1.1","server.address":"example.com","server.port":443,
 "client.address":"192.0.2.7","user_agent.original":"curl/8.5.0",
 "http.response.status_code":200,"http.response.body.size":3,
 "unit.application.name":"blog","unit.application.type":"php",
 "unit.request.id":"a5c6d1394901ba849e30c980b1c3d057","unit.request.duration":0.004}
```

It is one line in the file. An empty value is left out, not written as `""` or
`"-"`. `service.name`, `service.version` and `service.instance.id` describe the
server, not the request: the shipper adds them once.

[freeunit#196](https://github.com/freeunitorg/freeunit/pull/196) now writes this
record for `"format": "json"`, without `server.port`, `unit.application.*` and
the three trace fields.

### Error log record (draft)

```json
{"timestamp":"2026-12-25T16:35:18.000Z","severity_text":"warn","severity_number":13,
 "body":"the access log format uses the ...","process.pid":31948,"thread.id":31948}
```

| FreeUnit level | alert | error | warn | notice | info | debug |
|---|---|---|---|---|---|---|
| `severity_number` | 19 | 17 | 13 | 10 | 9 | 5 |

This is the syslog mapping from the data model appendix. A line from an
application's stderr has no level of ours, so it gets `body` and no severity.

`trace_id`, `span_id` and `trace_flags` are the names OpenTelemetry gives for
logs that are not OTLP (`specification/compatibility/logging_trace_context.md`).

## Following the spec

[`tools/otel_semconv.py`](../../tools/otel_semconv.py) keeps the definitions of
our names (stability, type, enum values, deprecation) in
[`data/otel/semconv.lock.json`](../../data/otel/semconv.lock.json).

```bash
python3 tools/otel_semconv.py check    # newest release against the lock
python3 tools/otel_semconv.py lock     # after a new version is set in subset.json
```

`check` exits 1 when one of our names changed. Checked against the older
`v1.38.0` it reports two changes (`process.pid`, `service.instance.id`), so it
does see a difference. It does not yet watch the logs data model, and nothing
runs it on a schedule.

Four names we need are still `development` upstream and may change:
`http.request.body.size`, `http.response.body.size`, `url.original` and
`thread.id`.

## Side findings for traces

- The span is always named `request`. semconv asks for the method, or
  method and route.
- Spans lack `url.query`, `server.port` and `error.type`.

## Steps, smallest first

1. Publish the object `format` above in the docs, with a collector example. No
   code. The example still has to be tried with a real collector.
2. Agree the names with freeunit#196 before it merges.
3. Server: typed values and an RFC 3339 time variable.
4. Server: variables for the trace context, `url.query` with redaction, scheme,
   protocol version and application.
5. Server: a JSON format for the error log.

Steps 3 to 5 fit the earlier log work: the writer contract
([#70](https://github.com/freeunitorg/freeunit-exp/issues/70)), the consumer
contract ([#75](https://github.com/freeunitorg/freeunit-exp/issues/75)), the
record bound ([freeunit#792](https://github.com/freeunitorg/freeunit/pull/792)),
header redaction ([freeunit#778](https://github.com/freeunitorg/freeunit/pull/778))
and the sink interface ([freeunit#954](https://github.com/freeunitorg/freeunit/pull/954)).

## Open questions

- Should `url.query` be in the default record at all, or only on request?
- Is a time with milliseconds needed, or are seconds enough?
