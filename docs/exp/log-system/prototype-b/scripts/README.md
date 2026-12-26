# Scripts of the access log study

Run from `locks/alog-b/`. Everything that measures takes `locks/measure.lock`.

1. Trees. `trees/master` = `git archive 6c39190c`, `trees/pr196` = `git archive dd880a10`,
   `trees/proto` = master with `../prototype.patch` (`git apply`).
   `python3 scripts/st-patch.py trees/<copy>` adds stage timers to a copy of master or of PR 196,
   `scripts/st-patch-proto.py` to a copy of the prototype, `scripts/al-patch.py` adds the allocation counter.
2. Container. `docker run -d --name alog-b --cap-add SYS_PTRACE -v $PWD/trees:/src:ro -v $PWD/scripts:/s:ro
   -v $PWD/out:/o -v $PWD/../load.c:/l/load.c:ro fu-php83-py sleep infinity`
3. Build. `docker exec alog-b /s/build.sh <tree>` for each tree; `docker exec alog-b gcc -O2 -pthread -o /tmp/load2 /s/load2.c`.
4. Tables. `TAG=<t> CELLS="<modes>" [LOADS="ret:1 ret:4 ret:8 app:4"] scripts/table.sh <rounds> <seconds>` writes
   `out/table/<t>-<round>.txt`. The modes are the cases of `scripts/round.sh`. `scripts/tab.py`, `tab2.py` and
   `stages.py` make the tables; `scripts/mkreport.py` puts them into `report.md` from `out/part*.md`.
5. Functional tests, inside the container, under the lock:
   `/s/fifo_all.sh 20000 2`, `/s/life_all.sh rotate|reconf|quit|term|kill|idle`,
   `python3 /s/full_test.py proto name '{"write":"async"}'`, `python3 /s/equiv_test.py`.

One cell: `/s/cell.sh <tree> <threads> <format> <seconds> [ENV=VALUE]`, with `ALOG='<members of access_log>'`,
`ROUTEOFF=1`, `ROUTE=app` in the environment.
