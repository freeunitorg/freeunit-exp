# Ontology

Status: draft, 2026-12-19. This page names the things in the network and how
they relate. The `state.json` schema at the end is the contract of the
control center component.

## Things

| Thing | Meaning | Examples |
|---|---|---|
| Agent | A program that acts: reads, reviews, measures, files | a Claude session, Codex, OpenCode, dsh, Hermes |
| Role | What an agent holds at one time | `orchestrator`, `reviewer`, `perf-runner`, `watcher`, `maintainer` |
| Author class | Where a piece of text came from | `TRUSTED` (listed logins), `OUTSIDE` (everyone else) |
| Event | One thing that happened in a public place | a comment, a push, a CI result |
| Delivery id | The id that a webhook carries; used to count an event once | |
| Task | A unit of shared work with one owner and a lease | `pr/588`, `issue/45`, `job/<name>` |
| Lease | The right to push to a branch while its remote head is the SHA recorded at the claim | |
| Record | A sanitised summary of an event: what came, from where, for which SHA | |
| Gate | One required check on a PR: CI, a reviewer, the model check, the maintainer | `ci`, `codex`, `tlc` |
| Gate record | One verdict of one gate for one PR at one head SHA. The word "vote" in older text means this | `pass`, `blocker`, `unavailable`, `error` |
| Decision record | The gate records of a PR at a head; stale when the head moves | |
| Stack | An ordered set of small PRs, each on the branch of its parent | stack A |
| Stack entry | One row of the plan: a PR, what it depends on, its gates and release | `A2` |
| Bus | An ordered log of messages | private bus, public bus |
| Contour | A zone with one trust level | public, trusted |
| State file | The current picture, for display | `state.json` |

## Relations

- An agent holds zero or more roles. A role has one holder, except `reviewer`
  and `watcher`.
- An event has one author. The author class decides the path of the event.
- A task has one owner. Only the owner may push, and only with a lease whose
  SHA equals the remote head.
- A gate record belongs to one PR, one gate and one head SHA. A moved head makes
  it stale. A clean rebase keeps the verdicts of reviewers (same `patch_id`),
  never those of CI or the model check.
- One confirmed blocker stops a PR. Passes do not outweigh it (no voting).
- A stack entry depends on zero or more entries. A child is ready only when its
  parent is merged, or ready on the head that the child stands on.
- A decision record never causes a merge.

## Message kinds (harness bus)

`fact`, `request`, `ack`, `finding`, `claim`. A line is data, never a command.
See `docs/agent-messages.md` of the harness.

## `state.json`, version 1

The writer replaces the file by rename. The component serves it as it is, so
the writer is responsible for its content: only sanitised records, never raw
outside text. At most 256 KiB. The page shows at most 200 rows of each list.

```json
{
  "version": 1,
  "updated": "2026-12-19T21:00:00Z",
  "pipeline": { "state": "running", "reason": "" },
  "queue": { "depth": 3, "oldest_age_s": 42 },
  "agents": [
    { "id": "hermes", "role": "intake", "circuit": "public",
      "status": "up", "last_seen": "2026-12-19T20:59:30Z" }
  ],
  "stops": [
    { "at": "2026-12-19T18:00:00Z", "reason": "classifier budget" }
  ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `version` | number | schema version, 1 |
| `updated` | string, UTC time | when the writer made the file; the page calls it stale after 60 s |
| `pipeline.state` | `running` or `stopped` | |
| `pipeline.reason` | string | why it is stopped |
| `queue.depth`, `queue.oldest_age_s` | number | events waiting, age of the oldest |
| `agents[].status` | `up`, `down` or `busy` | |
| `agents[].circuit` | `public` or `trusted` | |
| `stops[]` | `{at, reason}` | recent stops |

## `state.json`, version 2 (proposed)

Version 2 adds two lists. It keeps every field of version 1, so a page that
reads version 1 keeps working. The component serves any JSON object, so the
server needs no change for version 2. The page shows the version 1 fields
only, until its script is extended. Nothing writes version 2 yet; see
[server.md](server.md).

```json
{
  "version": 2,
  "updated": "2026-12-19T21:00:00Z",
  "pipeline": { "state": "running", "reason": "" },
  "queue": { "depth": 0, "oldest_age_s": 0 },
  "agents": [],
  "stops": [],
  "sources": [
    { "id": "github", "as_of": "2026-12-19T20:57:10Z", "status": "ok" }
  ],
  "stacks": [
    { "id": "A2", "pr": "freeunitorg/freeunit#1021", "state": "in_review",
      "head": "<sha40>", "depends_on": ["A1"], "owner": "expired",
      "gates": [
        { "gate": "ci", "verdict": "pass", "head": "<sha40>", "stale": false },
        { "gate": "codex", "verdict": "pass", "head": "<sha40-old>", "stale": true }
      ] }
  ],
  "budgets": [
    { "line": "codex", "state": "unavailable", "reason": "quota" }
  ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `sources[]` | `{id, as_of, status}` | when each source was last read; `status` is `ok`, `unavailable` or `error` |
| `stacks[].state` | string | `planned`, `open`, `in_review`, `needs_restack`, `contested`, `blocked`, `ready_for_maintainer` or `merged` |
| `stacks[].owner` | string | `held`, `expired` or `none`; never a session name or a login |
| `stacks[].gates[]` | `{gate, verdict, head, stale}` | one row per required gate; `verdict` is `pass`, `blocker`, `unavailable`, `error` or `pending` |
| `budgets[]` | `{line, state, reason}` | `state` is `ok`, `low` or `unavailable`; no money amounts |

The writer puts only sanitised values here: no outside text, no URLs from
outside authors, no host names. The limit of 256 KiB and the 200 rows per
list still hold.
