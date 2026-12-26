# Log system study, December 2026

Tracking issue: https://github.com/freeunitorg/freeunit-exp/issues/220. The issue has the current state; these files are the drafts and the data behind it.

| File | Content |
| --- | --- |
| `logging.md` | design and order of work for the new log writer |
| `synchronization.md` | map of all locks of the server and libunit, with cost, lock order and findings S1 to S7 |
| `survey.md` | how other servers log, and the history of our code |
| `lock-measure/` | counters for the lock functions, a load client, the runner and the results |

Both drafts are meant for `docs/` of the server repository. Base: master 6c39190c.

`lock-measure/run.sh` runs in a container with the source copied to its first argument and this directory mounted at `/l`. It needs gcc and Python 3 with its headers. The host had 4 CPUs that the client shared with the server, so use the numbers to compare, not as limits.
