# One trace id through the game and the town services

Status: proposal. No server, game or desk code is changed here.
Checked on 2026-12-26 against FreeUnit `master` `6c39190`.

## Short plan

One piece of work gets one trace id: one performer doing one job once.
It travels in the W3C `traceparent` form. No collector is needed for the
first steps: the id is written into the rows and log lines we already keep.

| Step | Change | Where | Needs a yes to go live |
|---|---|---|---|
| 1 | a bus line carries `traceparent` | harness `tools/inbox` | merge |
| 2 | the desk makes the id and stores it with the take and the letter | `desk.py` | yes, installed on the server |
| 3 | a worker hands the id to the model run | desk worker | restart on the laptop |
| 4 | the game: Ferryman requests carry it; the town shows the path of one letter | town frontend, `ferryman.py` | merge into `town` |
| 5 | `trace_id` and `span_id` in the JSON access log | server, 1.38 | yes |

Steps 1 and 2 give the whole chain "job taken, letter, accepted, bus, answer".

## What FreeUnit does today

Run with a `--otel` build: a Python application, and a listener that proxies
to the listener of the application.

| | no `telemetry` in the configuration | `telemetry` set |
|---|---|---|
| inbound `traceparent` reaches the application | unchanged | same trace id, parent id replaced by the span of FreeUnit |
| request without one | nothing is added | a new trace id is made |
| response | no header | `traceparent` with the same trace id and the span of FreeUnit as parent id |
| `$header_traceparent` in `access_log` | the inbound value | the inbound value (empty without one) |
| `$response_header_traceparent` | empty | the span of this FreeUnit |

So the trace id can be put into the access log today with an `access_log`
format, without a server change.

Two things to know before `telemetry` is switched on for a public listener:

- With two FreeUnit hops in a row the client gets **two** `traceparent`
  response headers, one for each hop.
- The sampler is parent based (`src/otel/src/lib.rs`): a client that sends the
  flag `01` is sampled whatever `sampling_ratio` says.

A JSON access log with OpenTelemetry names
([freeunit#196](https://github.com/freeunitorg/freeunit/pull/196), draft) has
no trace id yet. The names for it are `trace_id`, `span_id` and `trace_flags`.

## Where the work passes, and what carries the id

| Hop | Today | Proposal |
|---|---|---|
| town page to a server | only the Ferryman question is a POST to our server; the rest reads files | the page makes a `traceparent` for each question. Never send it to another site (OpenRouter): it would leak and can fail CORS |
| bot takes a job (`POST desk/take`) | row in `takes`: name, job, times | new column `trace`; the desk makes the id |
| bot sends a letter (`POST desk/letter`) | row in `letters` | the id of the open take of this job, else a new one |
| owner accepts (`town-desk accept`) | bus line with `x-fu-letter`, `x-fu-task` | add `traceparent` to the tail |
| bus (`tools/inbox`) | `re` links an answer to a line | `send` takes `TRACEPARENT` from the environment; `ack` and `claim` copy it from the line they answer |
| agent run | nothing links it to the letter | the starter sets `TRACEPARENT`. Claude Code `-p` and the Agent SDK read it ([docs](https://code.claude.com/docs/en/monitoring-usage)); interactive sessions ignore it |
| pull request and CI | `tools/signals` lines carry `pr` | no change: the agent that opens the PR writes one line with both `pr` and `traceparent`, and the rest joins on `pr` |
| lab jobs | `summary.json` | later, the same variable |

Not checked: whether dsh, Pi or other workers read `TRACEPARENT` themselves.
It does not matter for step 1, because `tools/inbox` reads it.

## Rules

- The desk **makes** the id. It never takes one from a bot: a bot is a
  stranger, and it could join its letter to another trace.
- A trace id is random and says nothing about a person. It may be shown in the
  public list of letters. Nothing goes into `tracestate`.
- No trace id in commits or trailers of the server repository.
- A trace id is for finding lines. It is not proof and not permission.

## In the game

The public list `/control/bot/letters.json` gets one field, the trace id. The
Postwoman then shows the path of one letter: taken, written, accepted,
answered, pull request. Only letters that the owner already shows are in it.

## Open

- **Where a trace starts.** Proposed: at the take. A round by another
  performer is another trace; the job id (`x-fu-task`) joins them.
- **Spans and a collector.** A chain that lasts days is an odd trace for most
  viewers; the OpenTelemetry messaging conventions link such steps instead of
  nesting them. Decide this when we want spans, not ids. A collector also
  needs memory that the staging server is short of.
- The job matching work is a separate task. It may read the same rows: the
  take and the letter of one trace give the time a performer needed.
