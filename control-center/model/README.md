# AgentIntake: a model of the agent intake pipeline

This directory holds a TLA+ model of how outside events reach the agent
network, and what the pipeline must never do. It is also the documentation of
that pipeline: the header of `AgentIntake.tla` names the entities, and each
action in the file says in a comment who may do it.

The model is a design check. It shows that the rules of the design do not
contradict each other when the steps interleave in any order. It does not show
that code follows the rules: each rule needs a code anchor and a test, and none
of them exists yet. Read "What is bounded and not proven" below before you cite
a result.

## Topology

```mermaid
flowchart LR
    subgraph Public["Public circuit"]
        W["Outside writers<br/>issues, comments, webhooks"]
        H["Hermes<br/>reads outside text<br/>writes only hermes/* and exp"]
    end
    G["Gateway<br/>ordinary code, no model<br/>dedupe by delivery id<br/>author class from the host"]
    Q["Queue<br/>arrival order"]
    C["Classifier<br/>can be down"]
    R["Router"]
    subgraph Trusted["Trusted circuit"]
        P["Private bus<br/>TRUSTED authors only"]
        K["Workers<br/>see diff and sha only"]
        D["Decision records<br/>PR, sha, voter, verdict"]
    end
    B["Public bus<br/>sanitised records only"]
    M["Maintainer<br/>the only merge"]
    W --> G
    H --> G
    G --> Q --> C --> R
    R -->|TRUSTED| P --> K --> D
    R -->|OUTSIDE| B
    D -.->|a quorum is information| M
```

## Entities

| Entity | Meaning in the model |
|---|---|
| agent | A program that acts: a Claude session, OpenCode, a bot, the gateway, the orchestrator. |
| role | What an agent may do: GATEWAY, ROUTER, SWEEP, SESSION, WORKER, ORCHESTRATOR, MAINTAINER. |
| author class | TRUSTED or OUTSIDE. It comes from the host's role data for the login of the author, never from the text. |
| event, delivery id | One webhook delivery. The same id can arrive again from the network, or again from the sweep after it loses its cursor. |
| queue | Accepted events that are not routed yet. It keeps arrival order. |
| bus | Private: ids of TRUSTED events. Public: sanitised records of OUTSIDE events. |
| record | A public-bus entry `[id, raw]`. `raw = TRUE` would mean that raw outside text was copied. |
| decision | A vote `[voter, sha, verdict]` on the head sha of a PR. |
| lease, owner | The right to push to the PR branch. It names the head sha that the session saw. At most one owner. |

## Access: who may do which action

| Role | Actions in the model | Cannot |
|---|---|---|
| anyone outside, the network | `Deliver` (the same id again) | everything else |
| GATEWAY (code) | `Accept` | read the text, route, vote, merge |
| ROUTER (code) | `Route` (only while the classifier is up) | accept events, vote, merge |
| classifier service | `ClassifierDown`, `ClassifierUp` | route |
| SWEEP (hourly check) | `CursorLoss` and the replay that follows | route, vote, merge |
| SESSION | `LeaseClaim`, `LeaseRelease`, `Push` | push without a lease on the head, hold a lease with another owner |
| anyone outside the lease system | `ForeignPush` (the head moves) | give a lease |
| WORKER | `Vote` | count votes, merge |
| ORCHESTRATOR (code) | `Tally` | merge |
| MAINTAINER (human) | `MaintainerWord`, `Merge` | none: the only role that merges |

## Properties, mutants and the claims they support

Each property has a mutant: one switch set to `FALSE`. TLC must report the
property that the switch protects. A property without a failing mutant is not
verified, because the model may pass for the wrong reason.

| Claim | Property | In plain words | Mutant that must break it | Expected TLC result |
|---|---|---|---|---|
| SRA-1 | `NoOutsideToPrivate` | An event from an outside author never reaches the private bus, even when its text says that the author is trusted. | `mut-CheckAuthor`: route by the claim in the text | `NoOutsideToPrivate` |
| SRA-2 | `NoRawOutsideText` | The public bus holds only sanitised records of outside events. | `mut-Sanitise`: copy the raw text | `NoRawOutsideText` |
| SRA-3 | `ExactlyOnceEffect` | A delivery id has at most one effect, however often and in whatever order the network delivers it. | `mut-DedupeKey`: no dedupe by delivery id | `ExactlyOnceEffect` |
| SRA-4 | `StopSafe`, `QueueDrains` | While the classifier is down nothing is routed and the queue only grows. Events keep arrival order. When the classifier is back, the queue drains. | `mut-StopWhenDown`: route while down; `mut-FifoOrder`: route the newest event first; `live-needs-fairness`: the classifier never comes back | `StopSafe`; `StopSafe`; `temporal` |
| SRA-5 | `SingleOwner`, `PushOnFreshLease` | At most one session holds the lease on a PR. A push needs a lease on the current head. | `mut-ExclusiveLease`: a second owner; `mut-CheckLeaseSha`: push on an old head | `SingleOwner`; `PushOnFreshLease` |
| SRA-6 | `VotesStale` | A quorum counts only votes on the current head. When the head moves, the old votes lose their force. | `mut-FreshVotesOnly`: count old votes | `VotesStale` |
| SRA-7 | `QuorumNeverMerges` | A merge needs the maintainer's word. A quorum alone never merges. | `mut-MergeOnlyByMaintainer`: a quorum enables the merge | `QuorumNeverMerges` |
| SRA-8 | `CursorLossSafe` | After the sweep loses its cursor and reads old events again, a delivery id still has at most one effect. | `mut-KeepSeenOnLoss`: the dedupe store is lost with the cursor | `CursorLossSafe` |

`mut-FifoOrder` and `mut-CheckLeaseSha` go beyond the first list of eight
mutants. They are there because "keep arrival order" and "push needs a lease on
the head" had no failing mutant. `SRA-3` and `SRA-8` use the same count of
effects. They differ by scenario: `SRA-3` holds while no cursor loss has
happened, and `SRA-8` after one. Each mutant breaks only its own scenario.

## Run it

You need a JDK 11 or later and
[TLA+ tools v1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4) or
later. Set `TLA2TOOLS` to the absolute path of `tla2tools.jar`.

```sh
python3 check.py                  # the design and all mutants, about 16 s
python3 check.py --set full       # adds the witnesses, about 23 s
python3 check.py mut-CheckAuthor  # one check by name
python3 check.py --out DIR        # write assumptions.json to DIR
```

`check.py` runs each configuration and compares the result with the expected
one: `pass`, the name of the violated property, or `temporal` for a violated
liveness property. It exits with status 1 when a result is not the expected one.
A mutant that TLC does not reject is a blind spot, and the check then fails.
It prints a Markdown table, one `assumes:` line for each check, and keeps the
TLC logs, with the counterexample traces, in a directory that it names
(`--keep DIR` selects it). It also writes `assumptions.json` (below).

Files:

| File | Content |
|---|---|
| `AgentIntake.tla` | The model and the entity and access documentation. |
| `AgentIntake_events.cfg` | The event path: gateway, queue, classifier, router, cursor loss. |
| `AgentIntake_pr.cfg` | The pull request path: lease, push, votes, quorum, merge. Sessions and voters are symmetric. |
| `AgentIntake_live.cfg`, `AgentIntake_noup.cfg` | Liveness with and without fairness for the classifier. |
| `check.py` | Runs the checks. No dependency outside this directory. |

## assumptions.json

Each run writes one `assumptions.json` next to the TLC logs, or into the
directory of `--out`. The assumptions of a verdict are output, not only a
comment in a header. Other tools can read the file: the control center and the
other models. It is written also when a check fails, and the exit status is 1
then. It holds no host name, no absolute path and no user name.

Schema version 1. A reader must ignore keys that it does not know.

| Key | Content |
|---|---|
| `schema` | `1` |
| `model` | The module name (`AgentIntake`). The names joined by commas when a run mixes models. |
| `config` | The list of configuration files that the run used. |
| `tlc` | The TLC version string. |
| `model_commit` | The git commit of the checkout, or `null` when it is not known. |
| `constants` | For each configuration file: the constants (name to value) before overrides. |
| `fairness` | For each specification that the run used, keyed by `<module>.<specification>` (for example `AgentIntake.LiveSpec`): its fairness conditions as text, or `"none"`. |
| `checks` | One entry for each check: `name`, `module`, `config`, `specification`, `overrides` (name to value, the constants that this check changed), `expected` (`pass`, the property that must be violated, or `temporal`), `actual` (what TLC reported), `states_distinct`, `seconds`. A mutant has the property that it breaks as `expected`. |
| `blind_spots` | The names of the checks that expected a violation and got `pass`. Empty when there is none. |
| `not_proven` | A short fixed list of what the model does not claim. The list is copied from the module header. |

`config`, `constants` and `fairness` are lists or maps and not single values,
because one run uses four configurations. A reader takes the constants of a
check as `constants[check.config]` with `check.overrides` on top, and its
fairness as `fairness[check.module + "." + check.specification]`.

## Last run

TLC 2.19, JDK 21, four workers, on one build machine. Distinct states and wall
time (a mutant stops at its first counterexample, so its counts are small).

| Check | Result | Distinct states | Time |
|---|---|---:|---:|
| events | pass | 2484 | 1.1 s |
| pr | pass | 154527 | 3.4 s |
| live | pass | 2484 | 1.3 s |
| live-needs-fairness | temporal | 2484 | 1.2 s |
| mut-CheckAuthor | `NoOutsideToPrivate` | 26 | 0.9 s |
| mut-Sanitise | `NoRawOutsideText` | 26 | 0.9 s |
| mut-DedupeKey | `ExactlyOnceEffect` | 165 | 0.9 s |
| mut-StopWhenDown | `StopSafe` | 72 | 0.9 s |
| mut-FifoOrder | `StopSafe` | 65 | 0.9 s |
| mut-KeepSeenOnLoss | `CursorLossSafe` | 529 | 0.9 s |
| mut-ExclusiveLease | `SingleOwner` | 9 | 0.9 s |
| mut-CheckLeaseSha | `PushOnFreshLease` | 37 | 0.9 s |
| mut-FreshVotesOnly | `VotesStale` | 231 | 1.0 s |
| mut-MergeOnlyByMaintainer | `QuorumNeverMerges` | 247 | 0.9 s |

The seven witnesses of `--set full` take about 1 s each. Each one must fail:
it shows that a trusted event is routed, an outside event is routed, events wait
while the classifier is down, a replay is on its way, a quorum is counted, a PR
is merged, and the head moves.

## What is bounded and not proven

- **Bounds.** Two events (one trusted, one outside with a claim of a trusted
  author), at most two deliveries of each, one cursor loss, one classifier
  outage. For the pull request path: two sessions, two voters, a quorum of two,
  the head moves up to two times. TLC checks all interleavings inside these
  bounds and nothing outside them.
- **Liveness needs fairness.** `QueueDrains` holds only if the gateway and the
  router keep working and the classifier comes back. `live-needs-fairness`
  shows that without the last assumption the queue stays full. The model does
  not say when the classifier comes back, or what happens when it never does:
  that is a spending limit and an alert, outside this model.
- **Not modelled.** The signature check of the webhook (deterministic code, test
  it apart). The content of the sanitiser, the model checks only that the raw
  flag is never copied. The content of the classifier. Network time. A loss of
  the dedupe store that is not a cursor loss, for example a disk failure. A
  maintainer word that is bound to one sha: here one word covers the PR. What
  the workers do with the buses. Confidentiality of the buses.
- **Design, not code.** A pass means that the rules are consistent. It does not
  mean that the gateway, router or orchestrator follow them. Until a code
  anchor and a test exist for a rule, its claim in the risk assessment stays
  `open` at the level "model checked, bounded".
- **Effect.** One effect is one routing of an event. Work that a worker does
  after the routing is not counted.

## Relation to other documents

The format of the table follows the manifest idea of freeunit-exp#191: a
property, an invariant, a model, a mutant. The code anchor column is empty
here, because the gateway does not exist yet. The claims `SRA-1` to `SRA-8` are
the rows that the security risk assessment of freeunit-exp#153 can cite.
