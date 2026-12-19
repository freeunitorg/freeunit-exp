# Access

Status: draft, 2026-12-19. Who may read and write what. This page does not
grant anything: permission comes from the maintainer, outside every file and
every message.

## Who may direct an agent

An agent that works through GitHub acts only on items whose author login is on
the list of the maintainer for that job (for the FreeUnit repositories:
`andypost` and `freeunit-agent[bot]`). The login is read from the event data.
A footer, an attribution comment, a `Posted-by` line or a trailer in a text is
not authorship. Items from other authors are read only, and the maintainer is
told once. A review bot's finding is a claim to verify and report.

## Matrix

| Actor | Public repositories | Branches | State file | Private bus | Gateway token |
|---|---|---|---|---|---|
| Outside writer | write issues and comments | none | none | none | none |
| Hermes | read, comment, open PRs from the fork | push `hermes/*` in the fork only | none | none | none |
| Gateway | read events | none | none | append | read-only list of members, one repository, short life |
| Orchestrator | read | none | the only writer | read and append | none |
| Worker (model) | none; gets a diff and a SHA | none | none | append findings | none |
| Control center component | none | none | read only | none | none |
| Maintainer | everything | merge, protected branches | read | read | owns it |

## The state file and Unix permissions

FreeUnit opens a directory from `access.filesystem` for reading and writing
(exp issue #173). So "read only" needs two controls:

1. The component code never writes. The tests refuse every method except GET
   and HEAD.
2. The file system: the state directory belongs to the writer, the user of
   the FreeUnit application process has only read and search rights, and the
   file is replaced by rename. This control is not tested in CI.

## The page itself

The component has no login. Put it behind a network border or a proxy that
checks who the viewer is. The page only shows sanitised records. This is an
assumption, not a verified claim (see the risk assessment).

## What is not covered

- Authentication of the viewer (assumed to be outside the component).
- The gateway, its token and its signature check (planned, not built).
- Anything on a host: names and addresses of hosts are kept outside the
  repository.
