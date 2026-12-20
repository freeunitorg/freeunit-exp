# This fork is the Hermes bot's workbench

A fork of [freeunitorg/freeunit](https://github.com/freeunitorg/freeunit). The default
branch is `main`: upstream `master` plus a few commits for the bots (these rules, CI for
the workbench, research notes). The fork's `master` only tracks upstream. The fork exists
so an unattended bot can open branches, run CI and file pull requests **without write
access to the release repository**. People fork upstream, not this repository.

## The rules

1. The bot never pushes to `freeunitorg/freeunit`. All of its commits land on branches in
   this fork; anything meant for upstream goes out as a pull request from this fork.
2. `main` is protected: changes arrive through a pull request from a branch, not by a
   direct push. Fork `master` only ever tracks upstream and gets no commits of its own.
3. Branch names carry the task: `hermes/<topic>` for the bot's own work,
   `hermes/pr-<n>-<topic>` when it is revising a specific upstream pull request.
4. Evidence over opinion. A change here needs the same gates as upstream
   (`AGENTS.md`): the test that fails on the pre-change code with the failing value
   quoted, a warning-free `./configure --hardening=strict` build, a measured number when
   one is claimed, and plain English.
5. This is public. No embargoed advisories, no private notes, no host names, no
   credentials, no text from a private session.
6. Pull upstream before you start. The fork's `master` is protected and can be behind
   (it was 353 commits behind on 2026-12-20). At the start of every task run
   `git fetch upstream`. Work meant for upstream (a fix, a test, a review of an upstream
   pull request) is based on `upstream/master`, not on the fork's `master` or `main`.
   Workbench changes (this file, the bot CI, research notes) are based on `main` and go
   to `main` by pull request. If the fork's `master` is behind, say so in the pull
   request and ask the maintainer to sync it; do not push to `master` yourself. Check
   again before you open or update a pull request.
7. CI here is the fork's own. A green run in this fork is evidence for a review, never a
   substitute for the upstream CI on the pull request.

## Staying current

Upstream always moves first. Two steps, in this order:

1. Fast-forward the fork's `master` to upstream:

   ```sh
   gh api -X POST repos/freeunitorg/freeunit-exp/merge-upstream -f branch=master
   ```

   or, from a clone, `git fetch upstream && git merge --ff-only upstream/master`. The
   `upstream-sync` workflow runs the same call daily. The ruleset `protect-master` has
   no bypass actor and requires a pull request, so the call is refused (HTTP 422) and
   the workflow ends green without moving anything. Until the ruleset lets the workflow
   token through, the sync needs a path the ruleset allows: a pull request into `master`,
   or a bypass actor on `protect-master`. "Sync fork" in the web page has not been tried
   since the ruleset was applied and may be refused the same way.

2. Rebase `main` onto the new `master`. This rewrites `main`. The ruleset `protect-main`
   (default branch) blocks non-fast-forward pushes and direct pushes, with a bypass for
   organisation admins only. So only the maintainer does this step, with
   `git push --force-with-lease`; a bot cannot. Branches that start from `main` then
   need a merge of the new `main` (no rebase of someone else's branch).

## GitHub App checklist (done once, by the maintainer)

- Install the bot's GitHub App on the `freeunitorg` organisation.
- Repository access: this fork (`freeunitorg/freeunit-exp`) and the research repo. Not the
  upstream `freeunitorg/freeunit` — the bot works through pull requests.
- Permissions: `contents: write` (push branches here), `pull_requests: write` (open and
  update PRs), `issues: write`, `checks: read`, `actions: read`. No `administration`, no
  `members`, no `secrets`.
- The bot's own clone should set `origin` to this fork and `upstream` to
  `freeunitorg/freeunit`.
