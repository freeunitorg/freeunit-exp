# Server side

Status: proposal, 2026-12-19. Nothing on this page is built. The page, its
two variants and the model exist; the program that writes `state.json` does
not. This page says what that program should be and why. The things it
names are defined in [ontology.md](ontology.md), the zones in
[topology.md](topology.md), the access rules in [access.md](access.md).

## Summary

1. The server is one program with no model in it: a collector and a reducer.
   It runs in a loop, and each cycle it builds `state.json` again from its
   sources.
2. It keeps no state of its own. There is no database, no broker, no queue
   and no "seen" store. A restart or a repeat run is safe by construction.
3. It runs on one machine that is always on, under its own Unix user, from a
   timer. It holds a read-only token.
4. Cloud sessions and the Hermes bot only produce facts. They write to GitHub
   (pull requests, comments, relay lines). They do not write `state.json`.
5. GitHub is the durable log between machines. The order of comments (by
   comment id) decides who was first.
6. Decisions are staged gates with a veto. They are not votes.
7. The program has no GitHub write token. "It never merges" is then a fact
   about its rights, not a rule that it must follow.

A webhook gateway, MQTT, Redpanda, OpenTelemetry and a task auction are
not part of the first step. See "Rejected options".

## Parts

| Part | Does | Pure function |
|---|---|---|
| `collect` | Reads the sources into raw JSON files. Uses conditional requests (ETag). | no (does I/O) |
| `reduce` | Takes raw files and `stacks.json`; writes gate records and the new `state.json`. | yes |
| `beat` | Every 30 s rewrites `updated` and `sources[].as_of` from the cache. | no |

`reduce` has no I/O except its input files and its output file. This is what
makes it testable in CI with recorded API answers (fixtures).

The state directory belongs to the writer user. The user of the page server
has read and search rights on it and no more (see [access.md](access.md)).
The writer replaces `state.json` by rename, so the page never sees a half file.

`updated` is the pulse of the writer. The page calls the file stale after
60 s. GitHub is polled every few minutes, so the age of the data is in
`sources[].as_of`, one per source.

## Sources

| Source | Read from | What counts as a verdict | Bound to a SHA by |
|---|---|---|---|
| CI | check runs of the head commit | all required checks `success` is pass; any `failure` is a blocker | the SHA in the request |
| Codex | the state comment of the bot (`codex-review-state:v1`) | `completed` and no unresolved finding is pass | `commit_sha` in the comment |
| Codex limit | the "usage limits" comment | `unavailable`; not a verdict | head at the time of the comment |
| DeepSeek (dsh) | a bus line `finding` with `pr`, `sha`, `verdict` | `no-blocker` or `blocker` | the `sha` field (make it required) |
| Other reviewers | a relay line `verdict: <repo>#<pr> — <sha40> — <verdict> — <model>` from a trusted login | as in the line | the 40-digit SHA in the line |
| Deep review (one per PR) | a gate in the task ledger plus a bus line | pass or blocker | the SHA that was read |
| Model check (TLC) | the result of the model repository CI, and the assumptions file | the named check gave the expected result and its mutant failed | code head, model SHA and assumptions digest |
| Budgets | `quota` file (the tool is planned) | not a verdict; fills `budgets[]` | none |

The collector never copies the text of an outside author. A record holds only
the login, the id, the SHA, a verdict from a closed list and a URL. The model
name in a record is the canonical name from `tools/reviewers.txt` of the
harness.

## Stacks and tasks

A plan file `stacks.json` holds the intent. A person edits it. One entry:

```json
{ "id": "A2", "pr": "freeunitorg/freeunit#1021",
  "unit": "what this small change does",
  "depends_on": ["A1"], "model_row": "TLS-7",
  "owns": ["src/nxt_openssl.c"],
  "gates": ["ci", "deepseek", "codex", "deep", "tlc"],
  "release": "1.38" }
```

`reduce` adds the dynamic part. Nobody edits it by hand: `head`, `base_ref`,
`base_sha`, `patch_id`, `behind_parent`, `owner`, `lease`, `gates` and `state`.

`state` moves along: `planned` (no PR yet), `open`, `in_review`,
`needs_restack`, `contested`, `blocked`, `ready_for_maintainer`, `merged`.

- `depends_on` is checked against the facts. The base branch of a child PR
  must be the branch of its parent. A difference is an error of the file
  check in CI.
- `needs_restack` means that the head of the parent is not an ancestor of the
  head of the child.
- The unit of ownership stays the ledger task: `pr/<n>` for a PR, `job/<id>`
  for a stack row that has no PR yet. No new kind of task is needed.

## Decisions: gates, not votes

Reviewers are not equal and not independent. One confirmed blocker must
block, and two cheap "ok" answers must not outweigh it. So the pipeline is a
chain of gates, each with a veto:

1. G0: CI and local checks.
2. G1: the first cheap reviewer (DeepSeek).
3. G2: Codex.
4. Fold the findings of G1 and G2 into one push.
5. G3: the deep review, once, on a stable head, for risky paths.
6. G4: the model check (TLC) for rows that have a `model_row`.
7. G5: the maintainer reads one diff.

A paid gate k is not requested until gate k−1 is pass on this head. CI and
TLC run always, because they are automatic.

A gate record (one JSON line, key `pr + head + gate`, written as an upsert):

```json
{ "v": 1, "pr": "freeunitorg/freeunit#1021", "head": "<sha40>",
  "base": "<sha40>", "patch_id": "<sha40>", "gate": "codex",
  "verdict": "pass|blocker|unavailable|error", "verified": false,
  "source": { "kind": "gh-comment", "id": 0, "login": "<bot login>" },
  "model": "Codex", "evidence": "<url | path:line@sha>",
  "at": "<UTC time>", "carried_from": null }
```

- A record is stale when its `head` is not the current head. The exception is
  a carry: if `patch_id` did not change (a clean rebase), the verdicts of the
  reviewers are carried with `carried_from` set. CI and TLC are never
  carried. Age alone does not make a record stale.
- For TLC a record is also stale when the model SHA or the digest of the
  assumptions file is different.
- `verified` is set only by someone who reproduced the input of the finding.
  A finding is a claim until then.
- `ready_for_maintainer` needs all of: every required gate is pass on the
  current head, no blocker with `verified: true`, the lease is whole, the
  parent is merged or ready.

The server never merges, approves, marks ready, closes, pushes or mentions
a reviewer bot. It does not repeat a paid request beyond its budget. It does
not take a bus line or a record as a permission.

## When a head moves

1. `reduce` sees a head that differs from the one of the last cycle. It makes
   one event with the key `(pr, new_head, "head_moved")`. The same key does
   nothing a second time. Merge conflicts are counted once in the same way,
   with the key `(pr, head, base_sha, "conflict")`.
2. All gate records for another head become `stale`. They stay in the log and
   the page shows them grey.
3. A carry by `patch_id` applies as above.
4. If the owner did not announce the new head (no `fact pushed <sha>` line),
   the lease is `broken`, the state is `contested`, and one line goes to the
   bus for the maintainer. No automatic action follows.
5. Children in the stack get `needs_restack`. Paid gates are not requested for
   them until the stack is rebuilt.

## Owner and lease

GitHub cannot tell the sessions of one login apart: all force-pushes on a
PR come from one login, and the head commits carry no session trailer. So a
branch protection by login is not possible, and the lease is a cooperative lock.

1. On one machine the task ledger already has `claim`, `lease-check` and a
   hook before the shell. It works where the hook is installed.
2. Between machines, a relay line `claim: #<pr> — <session> — <ref> — <sha40>`
   in the issue channel of the stack:
   - The first live claim wins, by comment id. After a write the session
     reads the channel again. If an earlier live claim of someone else exists,
     it is not the owner.
   - The current text of the relay document says "the last line wins". For a
     lock this is wrong: two sessions can both think they own the head. It
     must change.
   - The time to live differs between the relay document (24 h for takeover)
     and the ledger (720 minutes). One value is needed.
3. Each push uses `--force-with-lease=<ref>:<sha from the lease>`. This stops a
   blind overwrite. It does not stop "read the head of someone else, then
   rewrite it", so item 2 is required.
4. A restack moves many heads. One owner holds the right to do it, and only
   at the points where the parent is merged. Between those points edits go in
   as fixup commits.

## Trust

- Who may direct an agent is decided by the `user.login` field of the event.
  The field `author_association` does not work for this: it is `NONE` for the
  bot account.
- Review bots are a separate list of sources of claims. Their text makes a
  gate record. It directs nobody.
- A signature inside a text (a footer, a `Posted-by` line, a trailer) is not
  authorship.
- When a webhook gateway exists, it must check an HMAC-SHA256 of the raw body
  (`X-Hub-Signature-256`, constant-time compare), drop repeats by the
  delivery id, accept only listed repository ids, answer 2xx at once and put
  the event in a file queue.

| Secret | Held by | Must not be held by |
|---|---|---|
| Read token of the collector (fine-grained: metadata, contents, pull requests, issues, checks; read only; the repositories in the plan) | the writer user, env file mode 0600 | models, Hermes, the page |
| Webhook secret (later) | the gateway user | everyone else, including the reducer |
| Keys of the model providers | a second Unix user (see the harness doc `agent-coordination.md`) | gateway, reducer, Hermes |
| GitHub write token | a session with the maintainer's word | reducer, gateway, workers |
| Key of the Hermes app | Hermes; rights on the experiment repository only | the trusted contour |

A worker gets a diff and a SHA, not a token.

## Cost and failure

- Polling all open pull requests every 5 minutes with PR, checks, comments
  and reviews needs about 4900 requests per hour. The limit is 5000. So only
  the pull requests in `stacks.json` are polled, with conditional requests.
- A source that fails gives `unavailable` with a reason. The gate stays
  `pending`. A timeout never becomes a pass.

| What is down | What happens |
|---|---|
| Codex quota | `unavailable`. Do not ask again that day. G3 is not blocked, but `ready` needs G2 or an explicit `n/a` with a reason from the maintainer. |
| Budget of the cheap reviewer | The first pass goes to the free line, marked with its model. A stop line goes to the bus. |
| A cloud session | Nothing is lost: facts are on GitHub. The lease ends by its time to live; the page shows `owner: expired`. |
| The collector or its machine | The page shows "stale" after 60 s and `pipeline.state: stopped`. Agents go on by their own rules. No new gate requests. |
| GitHub API | The last raw files stay. `sources[].as_of` gets old. No new records. |
| TLC (no jar, timeout) | `error`; the gate stays `pending`. A mutant that TLC does not reject is a fail, not a pass. |

## What to model

The TLA+ model in [../model/README.md](../model/README.md) holds the intake
properties. For the server add these, each with a mutant that must fail:

| # | Property | Mutant that must fail |
|---|---|---|
| P1 | GateFreshAtHead: `ready` implies every required gate is pass on the current head, or carried at an equal `patch_id` | a carry without the `patch_id` check |
| P2 | BlockerVeto: a confirmed blocker on the head means not `ready`, whatever the number of passes | a majority rule |
| P3 | UnavailableNeverPasses: a source in `unavailable` gives no pass | a timeout that counts as pass |
| P4 | StackOrder: a child is `ready` only if the parent is merged, or `ready` on the head the child stands on | the check of the parent head removed |
| P5 | FirstClaimWins: with a delayed read of the channel, at most one session thinks it is the owner | "the last line wins" |
| P6 | RestackSingleWriter: only the stack owner moves the heads, and after a move all children are `needs_restack` | a restack by any PR owner |

Leave to ordinary tests: the parser of the Codex comment, the HMAC check, the
list of logins, the sanitiser, the atomic rename, the schema and the 256 KiB
limit, the ETag, the budget arithmetic and the token rights (a write must
give 403).

Name in the assumptions file what the model cannot show: that the word of
the maintainer is bound to one SHA, and that the order of GitHub comments is
a total order.

## First increment

`cc-state build --fixtures <dir>`, tested in CI of the harness on recorded
API answers for a small stack. It is done when:

- the tests of `control-center/tests` pass on its output file;
- the stack is derived from the base branches of the pull requests;
- a Codex record for an old head is marked `stale`;
- two runs on the same input give the same file (the `updated` field aside).

## Rejected options

| Option | Why not now |
|---|---|
| MQTT, Redpanda and OpenTelemetry now | No plan step needs a delay below some minutes. Review answers take minutes. |
| A webhook gateway as the first step | It needs a public entry, a secret and a long-running process that reads outside text. Polling is enough. |
| A task auction or routing by capability | One customer. Reviewers are not interchangeable. The routing table fixes the lines. |
| A new repository for the bus | The relay is small. A repository adds CI and releases for little code. |
| A database or an MCP server | The state can be derived from the sources. |
| Voting and quorum | See "Decisions". |
| GitHub Actions as the host of the reducer | It cannot see the private bus and the quota files, it runs on outside comments, and its schedule is not exact. Use Actions to test `reduce`. |
| A model inside the reducer or the gateway | A model in a point of trust makes it non-deterministic. |
| Session tokens from the gateway, a reputation registry | Temporary agents already come with a GitHub identity. Nothing needs them. |

## Open decisions for the maintainer

1. Which always-on machine hosts `cc-state` (a role from the host list, not a name)?
2. Do we merge the relay branch of the harness into `main` and close the question of a separate bus repository?
3. The lock rule: "the first live claim wins", with one time to live of 12 h or 24 h?
4. Where does `stacks.json` live: the harness, the experiment repository or the model repository?
5. May verdicts be carried by `patch_id` after a clean rebase, for each of the three reviewers?
6. When the Codex quota is gone: wait for the next day, or allow `n/a` with a reason for paths that are not risky?
7. Do we want separate GitHub identities per line (then the lease can be enforced), or does the lock stay cooperative?
8. Is the TLC gate required only for rows that have a `model_row`, and does stack A wait for the model manifest?
