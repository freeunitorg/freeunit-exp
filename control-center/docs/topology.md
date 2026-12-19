# Topology

Status: draft, 2026-12-19. This page describes the planned network of the
control center. Only the page, its two variants (`static/`, `component/`) and the model exist. The gateway, the
queue and the buses are a plan; each box below says which.

## Zones

```mermaid
flowchart LR
    subgraph PUB["Public contour (text from anyone)"]
        W["Outside writers: issues, comments, webhooks"]
        H["Hermes (freeunit-agent[bot]): reads outside text, writes only hermes/* and exp"]
    end
    subgraph GW["Gateway (plain code, no model) - planned"]
        V["verify signature"] --> A["check author login and role"] --> Q["queue, dedupe by delivery id"]
    end
    subgraph TR["Trusted contour"]
        PB["private bus"]
        WK["workers: models that review and measure"]
        DR["decision records"]
        ST["state file (written by the orchestrator)"]
        CC["control center component (read only)"]
    end
    M(("maintainer"))
    W --> V
    H --> V
    Q -->|"trusted author: as it came"| PB
    Q -->|"outside author: sanitised record only"| PUBBUS["public bus"]
    PB --> WK --> DR
    DR --> ST --> CC
    DR -.->|"gates never merge"| M
```

## Boxes

| Box | Does | Status |
|---|---|---|
| Outside writers | Anyone who can write in a public repository | exists |
| Hermes | Reads outside text, files tasks, pushes only to `hermes/*` in the fork | exists |
| Gateway | Checks the signature and the author, queues events, never runs outside text | planned |
| Private bus | Tasks and findings from trusted authors | exists as files per machine (harness); cross-machine part planned |
| Public bus | Sanitised records: what came, from where, for which SHA | planned |
| Workers | Models that review and measure; get a diff and a SHA only | exists in part (reviews run by hand) |
| Decision records | Gate records tied to a PR and a SHA (see [server.md](server.md)) | planned |
| State file | One JSON file with the current picture | defined here ([ontology](ontology.md)) |
| Control center | Shows the state file; read only | this directory |

## Rules of the borders

1. The border is one-way. The public contour stores data. The trusted
   contour takes what it chooses and never runs text from the other side.
2. Only the gateway looks at outside text, and it only classifies it.
3. The control center shows sanitised records. It never shows raw outside text.
4. A stopped classifier stops the pipeline: events wait in the queue and
   nothing passes unchecked.
5. Passing gates are information, and one confirmed blocker stops a PR. Merging is the maintainer's action.

Related: `docs/agent-coordination.md` and `docs/agent-messages.md` of the
harness (the bus format and the authority tiers), exp issue #153 (what a
downstream manufacturer needs).
