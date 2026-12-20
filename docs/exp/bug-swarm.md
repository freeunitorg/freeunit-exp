# Bug swarm: prompts and how to run them

A static bug hunt over the FreeUnit C source: many cheap finder runs, one per
slice and bug class, then a few strong verifier runs on the shortlist, then
ASan or a test for what survives. First run on master `de90e36` (2026-12-19);
the fixes are in freeunitorg/freeunit PR #1122 (open as of 2026-12-20).

The prompts are Claude Code subagents in `.claude/agents/`, so a session
started in this repository can call them by name. Model and effort are in the
frontmatter; an `effort` or `model` given on the Agent call overrides them.

| Agent | Prompt | Default | Use for |
|---|---|---|---|
| `swarm-hunter` | v1 | Haiku, medium | the wide first pass, slice x class L/U/M |
| `swarm-hunter-v2` | v2 = v1 + thread model + procedure | Sonnet, medium | Sonnet/Opus runs, second pass over slices where v1 found nothing |
| `swarm-verifier` | stage 2 | Fable, medium | verdicts on the shortlist, a few candidates per run |

## Running it

1. Cut the files into slices of about 1000-1500 lines (`file lines a-b`), with
   neighbouring slices overlapping a little.
2. Start one `swarm-hunter` per slice and class. Task text: the slice and the
   class letter, for example `src/nxt_router.c lines 2704-4023, class U`.
   Ask for the reply to be written to a file when you run many at once.
   Claude Code ran at most 32 subagents at a time.
3. Re-run any run that returned no report; a repeat usually finds the bug.
4. Merge the CANDIDATE blocks into a shortlist with ids `C<n>`, dropping
   duplicates.
5. Start `swarm-verifier` runs, each with the shortlist path and a few ids.
6. Prove CONFIRMED/LIKELY under ASan or with a regression test before a fix.

## What the comparison showed

Twelve tasks with a known answer (11 real bugs and one negative control),
master `de90e36`. Hits out of 11:

| Model, effort, prompt | Hits | Tokens | Negative control |
|---|---|---|---|
| Haiku medium v1 | 9 | 1.09M | clean |
| Haiku low v1 | 5 | 0.93M | false positive |
| Haiku high v1 | 7 | 1.22M | false positive |
| Haiku xhigh v1 | 8 | 1.44M | false positive |
| Haiku max v1 | 9 | 2.06M | clean |
| Haiku medium v2 | 7 | 1.06M | clean |
| Sonnet medium v1 | 6 | 0.84M | clean |
| Sonnet medium v2 | 7 | 0.86M | clean |
| Opus medium v1 | 6.5 (B9 half: found the leak, C10 only as a low secondary) | 0.87M | clean |
| Fable medium v1 | 7 | 0.98M | clean |

The set was built from the first Haiku medium swarm, so it favours that
configuration: bugs Haiku missed are not in it. Opus and Fable found other real
bugs outside the set, which is why they verify rather than hunt.

- Haiku medium is the finder: same recall as max at half the tokens, and per
  token it costs 20x less than Sonnet and 80x less than Fable (API list price,
  $ per 1M input/output tokens, 2026-12: Haiku 5.5 0.10/0.50, Sonnet 5.5 2/10,
  Opus 5.5 4/20, Fable 5.2 8/40).
- v2 removed empty runs and false positives for both Haiku and Sonnet, and
  lifted Sonnet from 6 to 7, but made Haiku cautious (9 to 7). Use v1 for the
  Haiku swarm and v2 for stronger models.
- A bug whose cause sits outside the slice (for example in a callee in another
  file) is not found by any model. Add slices over the callees for that.
