# The access log: where the time goes, and a cheaper path

Status: study with a prototype. Code base: master `6c39190c`. Machine: Linux
x86-64, kernel 6.18, 4 CPUs in a virtual machine, gcc 13.3, `-O2`.
Date: 2026-12-26.

Each claim has a mark. VERIFIED means that I read the code (file and line of
`6c39190c` are given) or that I ran it (the command is given). GUESS means that
nobody measured or read it.

## 1. Summary

1. With 1 router thread one text record costs about 1.07 µs in the handler:
   0.49 µs is `write()`, 0.40 µs is the rendering, the locks are 0.06 µs.
   With 4 router threads the same record costs 9.7 µs of wall time, and 6.7 µs
   of that is the wait for `access_log->mutex`. VERIFIED (section 3).
2. The JSON object format costs 2.1 µs with 1 thread, the record of pull
   request 196 costs 3.1 µs. The record is built in 22 (object format) or 11
   (PR 196) pool allocations, and each value byte is read 4 or 5 times.
   VERIFIED (section 4).
3. The prototype has all the modes of the decision of 2026-12-26 in one
   binary, switched by configuration: off, route off, `sync`, asynchronous
   with drop, asynchronous with wait. For each mode the sum of the written
   and the lost records was equal to the number of answers in every run.
   VERIFIED (section 6).
4. The asynchronous default costs 0.6 % of the requests/s with 1 router
   thread and 3.4 % with 4, where `sync` costs 8 % and 13 % and master 10 to
   11 % and 15 to 25 %. Two equal cells differed by up to 14 % in these
   rounds. VERIFIED (section 6.1).
5. The writer thread must not be woken for each iteration of an event loop.
   That version cost more router CPU than `sync` with 1 thread. The writer
   sleeps for a flush interval of 1 ms. VERIFIED (section 6.2).
6. A ring of 64 KiB for each router thread drops records when all CPUs are
   busy, although the disk is free: the writer thread gets no CPU. The first
   versions lost up to 0.9 % of the records of a cell. The final version
   lost 11 records in one of 12 cells with text records. This is the main
   risk of "drop" as the default. VERIFIED (section 6.3).
7. A compiled record builder writes the same bytes as master and as PR 196
   (tested on 9 requests with hostile headers). The record of PR 196 is
   built in 335 ns in place of 2048 ns, with 5 allocations in place of 11.
   With 4 threads the server made 281,000 requests/s with that record, PR 196
   made 160,000, and without a log 300,000. VERIFIED (section 5).
8. Pull request 954 hands one record to the sink and keeps the retry budget
   of a router thread. Both block batching. A changed interface is in section
   8.3.
9. Recommendation: land the route switch; then the rings and the writer
   thread; then 954 with the changed interface; then the builder; then 196
   on the builder. Section 8.4.

## 2. How the numbers were made

- Container image `fu-php83-py`, no `--network host`. The trees are mounted
  read-only and copied inside. Builds: `scripts/build.sh <tree>`, the flags of
  `locks/run2.sh`, 2 make jobs.
- Load: `scripts/load2.c`, which is `locks/load.c` plus a latency histogram.
  3 client threads, 40 keep-alive connections each, on the same 4 CPUs as the
  server. One cell is one start of `unitd`, 3 seconds of load, and a stop
  with SIGQUIT: `scripts/cell.sh`.
- "Router CPU per request" is the CPU time of all threads of the router
  process (`/proc/<pid>/task/*/schedstat`) divided by the number of answers.
  It includes the writer thread.
- The lock `locks/measure.lock` is held for each group of cells. One group is
  one load with all modes, 40 to 60 seconds.
- Other jobs used this machine during the work. `scripts/round.sh` starts a
  cell only when processes outside the container use less than 0.25 CPU, and
  repeats a cell once when they used more than 0.30 CPU during the load. A
  cell that was still disturbed is marked `dirty=1` and left out of the
  tables.
- The order of the modes is rotated from round to round.
- In the first runs some groups held the lock for more than 2 minutes,
  because the gate waited for a quiet machine. `round.sh` now stops waiting
  and repeating after 75 seconds of a group. The builds of the patched
  copies were made under the lock too, one tree for each lock period, so
  that they did not disturb a measurement.
- The A/A noise floor is unchanged master with the log, twice in each round.
  Even with the gate, two equal cells of one round differed by 2 to 8 % in
  the median and by up to 24 % in requests/s. Read each table with its A/A
  line. A difference below that line is not a result.
- The stage times are from `rdtsc` in a patched copy
  (`scripts/st-patch.py`). One `rdtsc` costs 14.5 ns here (`scripts/tsc.c`).
  The column "net" has that cost subtracted.

Commands, from the work directory:

```
docker run -d --name alog-b --cap-add SYS_PTRACE -v $PWD/trees:/src:ro \
    -v $PWD/scripts:/s:ro -v $PWD/out:/o -v $PWD/../load.c:/l/load.c:ro \
    fu-php83-py sleep infinity
for t in master pr196 proto; do docker exec alog-b /s/build.sh $t; done
docker exec alog-b gcc -O2 -pthread -o /tmp/load2 /s/load2.c
TAG=v CELLS="off route-off sync async-drop async-wait async-0 batch master-a master-b" \
    scripts/table.sh 3 3          # rounds, seconds per cell
python3 scripts/tab.py out/table/v-*.txt
```

`trees/master` is `git archive 6c39190c`, `trees/pr196` is `git archive
dd880a10`, `trees/proto` is master with `prototype.patch`.

## 3. Where the time of one record goes

Static `return 200`, default text format (a record of 75 bytes), the object
format with the same 7 values (about 200 bytes) and `"format": "json"` of
PR 196 (about 370 bytes). Median of 3 runs of 3 seconds, range in brackets.
All 36 cells were clean. Tree `master-st` and `pr196-st`, command:

```
TAG=st CELLS="st-text st-text-13 st-text-14 st-text-15 st-obj st-sem" \
    LOADS="ret:1 ret:4" scripts/table.sh 3 3
python3 scripts/stages.py out/table/st-*.txt
```

### 3.1 One router thread, nobody waits for the mutex

Nanoseconds for one record, timer cost subtracted. VERIFIED (run).

| Part | Text | Object format | PR 196 |
| --- | --- | --- | --- |
| Handler in all | 1068 (1034 to 1255) | 2126 (2111 to 2153) | 3063 (2648 to 3537) |
| Render the variables | 404 | 471 | 381 (2 variables) |
| of that: lookup and handlers of 7 variables | 173 | not split | not split |
| of that: escape scan, `\xHH` rules | 56 | - | - |
| of that: allocate the line and copy | 54 | - | - |
| of that: the rest (query, array of parts, loop) | about 120 | - | - |
| UTF-8 check, 7 calls | - | 62 | inside "build" |
| Timestamp (`clock_gettime`, `gmtime`, `sprintf`) | - | - | 165 |
| Build the `nxt_conf_value_t` object | - | 74 | 293 + 34 |
| Length pass of the JSON printer | - | 218 | 602 |
| Allocate the record | - | 3 | 13 |
| Print pass of the JSON printer, with the escaping | - | 159 | 408 |
| Record context allocation | 8 | 9 | 15 |
| Mutex lock, no contention | 17 | 18 | 24 |
| Torn check and loss marker (spin lock) | 16 | 16 | 21 |
| `write()` | 491 (481 to 579) | 558 | 810 (688 to 895) |
| Mutex unlock | 26 | 27 | 32 |

The same split by the question of the brief:

| | Text | Object format | PR 196 |
| --- | --- | --- | --- |
| Rendering of variables | 290 ns, 27 % | 470 ns, 22 % | 380 ns, 12 % |
| Escaping and UTF-8 | 56 ns scan, a part of the 54 ns copy | 62 ns check; the escaping is inside the two printer passes | inside the two printer passes |
| JSON building (object, length pass, print pass) | - | 454 ns, 21 % | 1350 ns, 44 % |
| Timestamp | inside the variables | inside the variables | 165 ns, 5 % |
| The locks | 59 ns, 6 % | 61 ns, 3 % | 77 ns, 3 % |
| `write()` | 491 ns, 46 % | 558 ns, 26 % | 810 ns, 26 % |

The sum of the object format column is smaller than its total: the loop over
the members has 22 timer reads, about 300 ns, that the table has subtracted.

The handler total agrees with the cost of the log in CPU time per request:
master with the text log used 730 to 800 ns more router CPU for one request
than without the log, in the median of 10 rounds (section 6.1).

### 3.2 Four router threads

Wall time for one record, nanoseconds. VERIFIED (run).

| Part | Text | Object format | PR 196 |
| --- | --- | --- | --- |
| Handler in all | 9692 (7898 to 10030) | 13778 | 17471 |
| Render and build | 543 | 1727 | 2318 |
| Wait for `access_log->mutex` | 6709 (5283 to 6999) | 8542 | 10735 |
| `write()` under the mutex | 973 | 1475 | 1834 |
| Mutex unlock (wakes a waiter) | 1274 | 1842 | 2389 |

With 4 threads 69 % of the time of a text record is the wait for the mutex
and 13 % is the unlock. The wait contains time without a CPU, because the
client runs on the same 4 CPUs. `write()` itself is twice as slow as with one
thread. The spin lock `access_log->lock` is taken for each record
(`nxt_router_access_log_mark_lost()`, `src/nxt_router_access_log.c:605`) and
costs 16 ns without contention.

The longer the record takes to write, the longer the others wait: PR 196 has
the longest record and the longest wait.

## 4. What master does for one JSON record

All lines are in `6c39190c`. VERIFIED (read) unless marked.

For the object format, `nxt_router_access_log_json()`,
`src/nxt_router_access_log.c:707`:

1. The record context: `nxt_mp_get()`, line 382.
2. An `nxt_conf_value_t` object with one slot for each member:
   `nxt_conf_create_object()`, line 721.
3. For each member a template query, lines 733 to 739. It runs
   `nxt_var_interpreter()` (`src/nxt_var.c:594`): an array of parts from the
   pool (line 608, grows at line 623), for each variable a cache lookup that
   inserts into a level hash (`nxt_var_cache_value()`, line 240), the handler
   of the variable, and a new string for the value of the member (line 667).
   Five handlers allocate their value: `$request_time`, `$time_local`,
   `$request_id`, `$body_bytes_sent`, `$status`
   (`src/nxt_http_variables.c:324`, 424, 487, 514, 536).
4. `nxt_utf8_sanitize()` reads the value once, line 761. It allocates only
   for a value that is not UTF-8.
5. `nxt_conf_set_member_string()` copies the name and the value into the
   object, line 766.
6. `nxt_conf_json_length()` walks the object, line 777. It reads each name
   and each value byte by byte with an overflow check for each byte
   (`nxt_conf_json_escape_length()`, `src/nxt_conf.c:2756`). The names are
   constant, and they are measured and escaped again for each record.
7. `nxt_mp_nget()` for the record, line 783.
8. `nxt_conf_json_print()` walks the object again and escapes byte by byte
   (`nxt_conf_json_escape()`, `src/nxt_conf.c:2793`), line 790.
9. The mutex, the marker check under the spin lock, one `write()`, lines 435
   to 456.

So a value byte is read by the handler copy, the UTF-8 check, the length
pass and the print pass, and then by the kernel.

Allocations for one record, counted by a patched pool
(`scripts/al-patch.py`, 1 second of load, about 120,000 records each).
VERIFIED (run):

| Format | Allocations | Bytes |
| --- | --- | --- |
| master, default text format | 9 | 403 |
| master, text `"$request_uri $status"` | 6 | 225 |
| master, object format, 7 members | 22 | 931 |
| PR 196, `"format": "json"` | 11 | 1155 |
| prototype, object format, compiled | 6 | 233 |
| prototype, PR 196 record, compiled | 5 | 240 |

PR 196 reads most values from the request and not through variables, so it
allocates less than the object format. Its cost is the printer: 1010 ns for
the two passes over 16 members.

### 4.1 What can be made once, when the configuration is applied

- The names with their punctuation. For member `i` one text: `{"name":"`
  for the first, `","name":"` for the others, and `"}` plus the newline at
  the end. The name is escaped once.
- The literal text of a member value, already escaped.
- For each value the kind: a text that needs escaping, an integer, a number,
  a time. An integer needs no quotes, no UTF-8 check and no escaping.
- For the record of PR 196 the whole program: the names are fixed and the
  values are fields of `nxt_http_request_t`.
- The redaction of PR 778 already works this way: it rewrites the format
  before it is compiled.

A request then appends to one buffer: the constant text, and each value
through one pass that copies, escapes and replaces a byte that is not UTF-8.
The pass takes 8 bytes at a time while none of them needs work, as
`nxt_var_escape()` does for the text format (`src/nxt_var.c:550`).

Not possible at configuration time: a member whose value is an njs template.
Its result is one string, and it is escaped as a whole after the call.

What remains in the prototype are 5 or 6 allocations: the record context, the
query object, the level hash of the variable cache, and the values of the
handlers that format into the pool. To remove them a variable needs a second
handler form that appends to a buffer. That is not in the prototype.

## 5. The compiled record builder

The prototype has it behind `"compiled": true`, a switch for the
measurement only. Code: `nxt_router_access_log_compile()`,
`nxt_router_access_log_fast()`, `nxt_router_access_log_semconv_fast()`,
`nxt_alog_json_string()` in `src/nxt_router_access_log.c`, and
`nxt_var_each()`, `nxt_tstr_query_each()` that give the pieces of a template
to a callback instead of a new string.

Same bytes. `scripts/equiv_test.py` sends 9 requests to four servers: a quote,
a backslash and a tab in a header, valid UTF-8 of 2, 3 and 4 bytes, a lone
lead byte, a truncated sequence, a surrogate, an overlong form, a raw 0x80, a
header of 3000 bytes, an empty header, a query with the signature keys of
PR 196, a member name with a quote. The time, the request id and the duration
are masked. VERIFIED (run):

```
object format: master against compiled                  SAME BYTES (9 records)
object format: master against compiled + async          SAME BYTES (9 records)
OpenTelemetry record: PR 196 against compiled           SAME BYTES (9 records)
```

Time in the handler for one record, 1 router thread, nanoseconds, timer cost
subtracted, median of 3 runs. Tree `proto-st`, modes `ps-*` of
`scripts/round.sh`. VERIFIED (run):

| Record | Build | Emit | Handler in all |
| --- | --- | --- | --- |
| text, master, `write()` for each record | 404 | 550 | 1068 |
| text, prototype `sync` | 382 | 525 | 938 |
| text, prototype asynchronous | 347 | 8 (copy to the ring) | 390 |
| object format, master | 1085 | 619 | 2126 |
| object format, old builder, asynchronous | 897 | 9 | 945 |
| object format, compiled, asynchronous | 311 | 11 | 359 |
| PR 196 record, PR 196 code | 2048 | 887 | 3063 |
| PR 196 record, compiled, `sync` | 357 | 670 | 1057 |
| PR 196 record, compiled, asynchronous | 335 | 14 | 390 |

"Emit" for the first rows is the mutex, the marker check, `write()` and the
unlock. The build of the object format in master is 1388 ns with 21 timer
reads inside; 1085 is the net value.

So the record of PR 196 is built in 335 ns in place of 2048 ns, and with the
ring the whole handler takes 390 ns in place of 3063 ns. The cost of the
writer thread is not in this table; it is in the CPU column of section 6.

Requests/s with the whole server, 4 rounds, paired with master without a
log. `TAG=r CELLS="m-nolog m-text m-obj pr196 p-obj-c p-sem-c
p-obj-ca p-sem-ca" LOADS="ret:1 ret:4" scripts/table.sh 4 3`, then
`scripts/tab2.py m-nolog`. VERIFIED (run):

| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU of the log, ns/request (paired with m-nolog) | Lost |
| --- | --- | --- | --- | --- | --- | --- |
| static, 1 thread | master, no log | 4 | 148901 (137945 to 158289) | 6586 | - | 0 |
| static, 1 thread | master, text | 4 | 132173 (115659 to 140900) | 7457 | +767 (+507 to +1846) | 0 |
| static, 1 thread | master, object format | 4 | 122870 (111705 to 129398) | 8048 | +1358 (+1199 to +2082) | 0 |
| static, 1 thread | PR 196, `"format": "json"` | 4 | 109803 (102669 to 117403) | 8986 | +2166 (+1859 to +3218) | 0 |
| static, 1 thread | object format, compiled, sync | 4 | 140713 (124353 to 142199) | 6987 | +642 (-182 to +1161) | 0 |
| static, 1 thread | PR 196 record, compiled, sync | 4 | 127482 (124029 to 139560) | 7645 | +1218 (-61 to +1446) | 0 |
| static, 1 thread | object format, compiled, async | 4 | 137622 (131860 to 142989) | 7382 | +812 (+152 to +1288) | 0 |
| static, 1 thread | PR 196 record, compiled, async | 4 | 141229 (117738 to 147989) | 7235 | +843 (-207 to +2029) | 0 |
| static, 4 threads | master, no log | 4 | 300497 (286381 to 323528) | 6619 | - | 0 |
| static, 4 threads | master, text | 4 | 233567 (223181 to 246870) | 8779 | +2401 (+1739 to +2850) | 0 |
| static, 4 threads | master, object format | 4 | 207434 (183162 to 216792) | 9943 | +3564 (+2950 to +4198) | 0 |
| static, 4 threads | PR 196, `"format": "json"` | 4 | 160353 (154609 to 176619) | 12698 | +6079 (+5537 to +6734) | 0 |
| static, 4 threads | object format, compiled, sync | 4 | 233266 (211062 to 267202) | 8883 | +2263 (+1954 to +2916) | 0 |
| static, 4 threads | PR 196 record, compiled, sync | 4 | 237948 (227014 to 265039) | 8866 | +2477 (+1469 to +2553) | 0 |
| static, 4 threads | object format, compiled, async | 4 | 283682 (264084 to 322080) | 7374 | +726 (+275 to +1393) | 1905 |
| static, 4 threads | PR 196 record, compiled, async | 4 | 281281 (266388 to 297423) | 7336 | +869 (+435 to +1182) | 9484 |

The two asynchronous rows have a ring of 64 KiB. Rounds 1 and 2 used
version 3 of the prototype and lost 1576 records of the object format and
9482 of PR 196; rounds 3 and 4 used the final version and lost 329 and 2
(section 6.3). With 1 thread the differences between the compiled rows are
inside the noise.

What differs from master:

- The timestamp of the compiled PR 196 record makes no system call. It uses
  the time that the thread keeps: the wall clock of the last second boundary
  plus the monotonic time of this iteration of the event loop. PR 196 calls
  `clock_gettime()` and `gmtime()` for each record, 165 ns.
- The literal text of a member and the value of a variable are escaped as
  separate pieces. A UTF-8 character whose first byte is in the template and
  whose second byte is in a variable is valid in master and becomes two
  U+FFFD here. GUESS that no configuration has this.
- A record that does not fit in the buffer of the thread (64 KiB in the
  prototype) is lost and counted with the reason "the record is larger than
  the buffer". This is the bound of PR 792, checked while the record is
  built, before memory is used for it.

## 6. The modes of the decision of 2026-12-26

All modes are in one binary and are switched by configuration:

| Mode | Configuration in the prototype |
| --- | --- |
| off | no `access_log` |
| route off | `"access_log": false` in the action of the route |
| sync | `"write": "sync"` |
| async, drop (the default) | `"write": "async"`, or nothing |
| async, wait | `"on_full": "wait"` |
| batch, for the comparison only | `"write": "batch"` |
| unchanged master with the log | tree `master` |

"batch" is the buffer of a router thread, written by that thread once in
each iteration of its event loop, under the mutex of the log. It is the
"per-engine buffer" of the brief. "async" is the same buffer and a writer
thread.

The asynchronous mode was changed three times after measurements. The
tables name the version:

| Version | Asynchronous mode | Runs |
| --- | --- | --- |
| 1 | the router thread wakes the writer at the end of each iteration with records | `t` |
| 2 | a flush interval can be set; default 0 | `u` |
| 3 | flush interval 1 ms by default; a router thread whose ring is more than half full writes it itself if the mutex of the log is free; a write that a pipe cut is continued | `v`, a part of `d` and `r` |
| final, `prototype.patch` | a router thread with a full ring waits up to 2 ms for the mutex; nobody holds the mutex while it waits for a pipe | `w`, `d`, the last two rounds of `r` |

The other modes did not change.

### 6.1 The table

Text format, record of 75 bytes, log file on the file system of the
container. 3 seconds for a cell. "Python" is the WSGI application with 4
processes behind one route step. Router CPU is for all threads of the router
process, the writer thread included. "Cost" is paired: the cell minus the
"off" cell of the same round, then the median.

The final prototype (`prototype.patch`), 3 rounds, all cells clean.
`TAG=w CELLS="off sync async-drop async-wait batch master-a master-b"
scripts/table.sh 3 3`. VERIFIED (run):

| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU cost of the log, ns/request (paired with off) | Requests/s against off (paired) | p99 us | Lost | written+lost-answers |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static, 1 thread | off | 3 | 158439 (156489 to 160622) | 6206 | - | - | 1090 | 0 | - |
| static, 1 thread | sync | 3 | 145103 (143775 to 147652) | 6833 | +551 (+543 to +677) | -8.1 % (-9.3 to -7.3) | 1140 | 0 | 120 to 120 |
| static, 1 thread | async, drop | 3 | 156689 (130047 to 157518) | 6476 | +241 (+186 to +1664) | -0.6 % (-19.0 to +0.1) | 1165 | 0 | 120 to 120 |
| static, 1 thread | async, wait | 3 | 154783 (126735 to 158377) | 6530 | +240 (+186 to +1884) | -1.1 % (-21.1 to -0.0) | 1225 | 0 | 120 to 120 |
| static, 1 thread | batch | 3 | 142357 (138934 to 153217) | 6941 | +791 (+254 to +810) | -11.2 % (-11.4 to -3.3) | 1370 | 0 | 120 to 120 |
| static, 1 thread | master with the log, a | 3 | 142240 (136863 to 143772) | 6886 | +733 (+680 to +933) | -11.4 % (-12.5 to -9.3) | 1230 | 0 | 120 to 120 |
| static, 1 thread | master with the log, b | 3 | 143237 (142492 to 143308) | 6902 | +696 (+598 to +799) | -9.6 % (-11.3 to -8.4) | 1125 | 0 | 120 to 120 |
| static, 4 threads | off | 3 | 324893 (303196 to 362565) | 5901 | - | - | 4305 | 0 | - |
| static, 4 threads | sync | 3 | 289132 (281716 to 292773) | 7555 | +1654 (+952 to +1890) | -13.3 % (-20.3 to -3.4) | 1505 | 0 | 120 to 120 |
| static, 4 threads | async, drop | 3 | 313963 (312340 to 341202) | 6592 | +470 (-87 to +691) | -3.4 % (-5.9 to +3.0) | 3225 | 0 | 120 to 120 |
| static, 4 threads | async, wait | 3 | 295661 (287842 to 330064) | 7028 | +751 (+590 to +1127) | -9.0 % (-11.4 to -2.5) | 3440 | 0 | 120 to 120 |
| static, 4 threads | batch | 3 | 305254 (299872 to 329556) | 6887 | +677 (+165 to +1246) | -7.7 % (-9.1 to +0.7) | 3440 | 0 | 120 to 120 |
| static, 4 threads | master with the log, a | 3 | 263319 (242314 to 275348) | 8102 | +2183 (+1380 to +2858) | -15.2 % (-33.2 to -13.2) | 1735 | 0 | 120 to 120 |
| static, 4 threads | master with the log, b | 3 | 256602 (244990 to 271651) | 8248 | +2191 (+1526 to +2715) | -24.6 % (-25.1 to -15.4) | 2040 | 0 | 120 to 120 |
| static, 8 threads | off | 3 | 280290 (256008 to 293230) | 8017 | - | - | 3365 | 0 | - |
| static, 8 threads | sync | 3 | 260994 (247236 to 265824) | 9421 | +1404 (+1250 to +1795) | -6.9 % (-9.3 to -3.4) | 1970 | 0 | 120 to 120 |
| static, 8 threads | async, drop | 3 | 278523 (257754 to 279874) | 8487 | +631 (+195 to +900) | -0.1 % (-5.0 to +0.7) | 2620 | 0 | 120 to 120 |
| static, 8 threads | async, wait | 3 | 261188 (255495 to 304376) | 8874 | +520 (-92 to +1065) | +2.0 % (-8.8 to +3.8) | 2615 | 0 | 120 to 120 |
| static, 8 threads | batch | 3 | 270551 (253002 to 284429) | 8339 | +696 (-15 to +1250) | -3.0 % (-9.7 to +5.7) | 2920 | 0 | 120 to 120 |
| static, 8 threads | master with the log, a | 3 | 249401 (247906 to 256350) | 9744 | +1900 (+1390 to +2053) | -11.6 % (-12.6 to -2.6) | 1980 | 0 | 120 to 120 |
| static, 8 threads | master with the log, b | 3 | 256076 (241233 to 266538) | 9658 | +1630 (+1307 to +2071) | -5.8 % (-12.7 to -4.9) | 1775 | 0 | 120 to 120 |
| Python, 4 threads | off | 3 | 125184 (124744 to 128157) | 13934 | - | - | 3675 | 0 | - |
| Python, 4 threads | sync | 3 | 119027 (116060 to 123446) | 15046 | +711 (+626 to +1570) | -4.6 % (-9.4 to -1.4) | 3390 | 0 | 120 to 120 |
| Python, 4 threads | async, drop | 3 | 127501 (117513 to 134773) | 14354 | +360 (-644 to +420) | +1.9 % (-5.8 to +5.2) | 3145 | 0 | 120 to 120 |
| Python, 4 threads | async, wait | 3 | 130130 (129246 to 130517) | 13992 | +58 (-780 to +188) | +4.0 % (+0.8 to +4.6) | 3415 | 0 | 120 to 120 |
| Python, 4 threads | batch | 3 | 125429 (119479 to 129035) | 14502 | +167 (+109 to +878) | +0.2 % (-6.8 to +3.4) | 3855 | 0 | 120 to 120 |
| Python, 4 threads | master with the log, a | 3 | 120677 (113789 to 123979) | 14808 | +936 (+606 to +1664) | -5.8 % (-8.8 to -1.0) | 3345 | 0 | 120 to 120 |
| Python, 4 threads | master with the log, b | 3 | 116841 (104949 to 128684) | 15137 | +802 (+124 to +3225) | -6.3 % (-18.1 to +2.8) | 3580 | 0 | 120 to 120 |

A/A noise floor of these 3 rounds:

```
  ret:1: n=3  requests/s |a-b| median 0.4 %, max 4.6 %;  CPU ns/request |a-b| median 66, max 335
  ret:4: n=3  requests/s |a-b| median 11.4 %, max 11.7 %;  CPU ns/request |a-b| median 532, max 667
  ret:8: n=3  requests/s |a-b| median 3.3 %, max 7.2 %;  CPU ns/request |a-b| median 240, max 593
  app:4: n=3  requests/s |a-b| median 3.7 %, max 13.9 %;  CPU ns/request |a-b| median 862, max 2289
```

The modes whose code did not change during the work, pooled over all runs
(6 to 11 clean cells; "route off" was not in the last run). VERIFIED (run):

| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU cost of the log, ns/request (paired with off) | Requests/s against off (paired) | p99 us | Lost | written+lost-answers |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static, 1 thread | off | 10 | 158702 (130083 to 167150) | 6205 | - | - | 1132 | 0 | - |
| static, 1 thread | route off | 8 | 158982 (126338 to 162489) | 6189 | +5 (-1383 to +1175) | -0.3 % (-14.6 to +22.2) | 1102 | 0 | - |
| static, 1 thread | sync | 12 | 142451 (119415 to 147652) | 6956 | +714 (-488 to +1653) | -9.8 % (-19.9 to +6.0) | 1272 | 0 | 120 to 120 |
| static, 1 thread | batch | 10 | 150923 (130666 to 154886) | 6498 | +480 (-1103 to +879) | -7.0 % (-12.3 to +16.1) | 1230 | 0 | 120 to 120 |
| static, 1 thread | master with the log, a | 10 | 140349 (134712 to 143772) | 7009 | +733 (-295 to +990) | -11.1 % (-14.0 to +3.6) | 1327 | 0 | 120 to 120 |
| static, 1 thread | master with the log, b | 10 | 141146 (108698 to 145846) | 6916 | +799 (-531 to +2403) | -11.3 % (-26.5 to +6.3) | 1327 | 0 | 120 to 120 |
| static, 4 threads | off | 10 | 334000 (285826 to 362565) | 5836 | - | - | 4292 | 0 | - |
| static, 4 threads | route off | 6 | 333036 (291599 to 364406) | 5923 | -243 (-698 to +957) | +3.2 % (-15.0 to +9.6) | 4167 | 0 | - |
| static, 4 threads | sync | 11 | 260836 (237073 to 292773) | 7674 | +1811 (+779 to +2657) | -16.8 % (-31.0 to -3.4) | 2105 | 0 | 120 to 120 |
| static, 4 threads | batch | 11 | 305254 (268180 to 338302) | 6886 | +656 (-274 to +1921) | -6.6 % (-21.8 to +11.3) | 3595 | 0 | 120 to 120 |
| static, 4 threads | master with the log, a | 11 | 268884 (241311 to 296092) | 7939 | +1862 (+1013 to +2858) | -15.4 % (-33.2 to -5.5) | 1760 | 0 | 120 to 120 |
| static, 4 threads | master with the log, b | 10 | 258011 (213196 to 312045) | 8162 | +1880 (+1145 to +3365) | -21.2 % (-37.9 to -5.5) | 1955 | 0 | 120 to 120 |
| static, 8 threads | off | 12 | 283713 (250409 to 321041) | 7659 | - | - | 3355 | 0 | - |
| static, 8 threads | route off | 9 | 285632 (256687 to 314433) | 7552 | -120 (-548 to +302) | +0.7 % (-4.6 to +9.0) | 3485 | 0 | - |
| static, 8 threads | sync | 11 | 263513 (221221 to 275460) | 9333 | +1503 (+1250 to +2471) | -6.9 % (-21.6 to -3.4) | 1850 | 0 | 120 to 120 |
| static, 8 threads | batch | 12 | 285955 (240717 to 318304) | 8229 | +448 (-159 to +1250) | -0.7 % (-9.7 to +9.5) | 2725 | 0 | 120 to 120 |
| static, 8 threads | master with the log, a | 12 | 257142 (228064 to 292176) | 9471 | +1589 (+591 to +2053) | -7.9 % (-14.6 to +1.4) | 1947 | 0 | 120 to 120 |
| static, 8 threads | master with the log, b | 12 | 255105 (232354 to 278924) | 9246 | +1612 (+709 to +2071) | -9.1 % (-14.5 to -0.6) | 1817 | 0 | 120 to 120 |
| Python, 4 threads | off | 10 | 128416 (117157 to 143395) | 13726 | - | - | 3717 | 0 | - |
| Python, 4 threads | route off | 6 | 128423 (117663 to 137701) | 13281 | +390 (-1036 to +1204) | -1.8 % (-6.5 to +9.8) | 3725 | 0 | - |
| Python, 4 threads | sync | 9 | 123446 (116060 to 142233) | 14560 | +948 (-509 to +1578) | -4.2 % (-9.5 to +10.5) | 3310 | 0 | 120 to 120 |
| Python, 4 threads | batch | 10 | 123583 (115114 to 137710) | 14304 | +712 (-225 to +1726) | -0.8 % (-15.1 to +7.0) | 3787 | 0 | 120 to 120 |
| Python, 4 threads | master with the log, a | 10 | 122246 (101390 to 134981) | 14502 | +941 (+255 to +3467) | -3.6 % (-21.2 to +2.1) | 3480 | 0 | 120 to 120 |
| Python, 4 threads | master with the log, b | 10 | 119868 (104949 to 136112) | 14882 | +981 (+124 to +3225) | -6.2 % (-18.1 to +2.9) | 3585 | 0 | 120 to 120 |

A/A noise floor, master with the log against itself in the same round:

```
  ret:1: n=10  requests/s |a-b| median 2.3 %, max 23.9 %;  CPU ns/request |a-b| median 207, max 1919
  ret:4: n=10  requests/s |a-b| median 8.3 %, max 15.9 %;  CPU ns/request |a-b| median 457, max 881
  ret:8: n=11  requests/s |a-b| median 3.3 %, max 7.7 %;  CPU ns/request |a-b| median 240, max 593
  app:4: n=10  requests/s |a-b| median 6.6 %, max 22.1 %;  CPU ns/request |a-b| median 767, max 3016
```

p99 is the latency that the client saw, in microseconds. The client has 120
connections in a closed loop on the same CPUs, so p99 shows how evenly the
threads were served and not what a real client would see.

"written + lost - answers" was 120 in each of the 408 cells with a log, in
every mode and every version: the 120 requests that were in flight when the
client stopped. So no record was lost without a count. VERIFIED (run).

What the tables show, with the A/A lines in mind:

- Route off is equal to off: +5 ns and -0.3 % with 1 thread, inside the
  noise for all loads. The check is one bit of the request (`r->log_off`),
  before the `if` condition and before any work.
- `sync` of the prototype is equal to master, as it must be.
- 1 thread: the log costs 8 to 12 % of the requests/s in `sync` and in
  master (550 to 800 ns of router CPU for a request), and 0.6 % in the
  asynchronous mode (240 ns).
- 4 threads: 13 to 25 % in `sync` and in master (1650 to 2200 ns), 3.4 % in
  the asynchronous mode (470 ns). The A/A difference is 11 % here, so "3.4 %"
  means "small", not a number.
- 8 threads on 4 CPUs, and the Python application: `sync` and master cost 4
  to 12 %. The buffered modes are inside the noise of "off".
- I cannot separate "async" from "batch" by throughput on this machine.
  "batch" cost 450 to 710 ns of router CPU for a request in the pooled runs,
  "async" 240 to 630 ns in the last run.
- "async, wait" lost nothing in any cell, and it is inside the noise of
  "drop". A thread that waits gives its CPU to the writer.
- The baseline in `docs/synchronization.md` is 12 % and 29 %. Here master
  costs 11 % with 1 thread and 15 to 21 % with 4 in the median, with single
  rounds up to 38 %. The client is not the same (`load2.c` reads the clock
  for each request) and the day is not the same.

### 6.2 The writer thread must sleep by the clock

The first version woke the writer thread at the end of each iteration of an
event loop in which records were written (row "async-0" in the first run,
`"flush_interval": 0` in the final prototype). With 1 router thread that
was one wake for about 32 records, and it cost more than it saved. VERIFIED
(run, 3 rounds, version 3 of the prototype, `out/table/v-*.txt`):

| 1 router thread | Requests/s against off | Router CPU cost, ns/request |
| --- | --- | --- |
| sync | -12.6 % | +1022 |
| async, wake for each iteration | -20.1 % | +2102 |
| async, flush interval 1 ms | -0.8 % | +254 |

The wake is a `futex` call of the router thread and a start of another
thread. In a virtual machine this is expensive. GUESS for the reason: the
other virtual CPU is halted and must be started by the host.

So the writer sleeps for a flush interval after each pass, 1 ms by default.
A router thread wakes it only from a sleep without work, or when its ring is
more than half full. Then a busy server makes about 1000 `writev()` calls in
a second, and a router thread makes none.

Trap found on the way: `nxt_sem_wait()` and `nxt_thread_cond_wait()` make
their deadline from the wall clock that the thread keeps
(`src/nxt_semaphore.c:132`, `src/nxt_thread_cond.c:87`), and that clock is
read once in a second in a build without debug
(`src/nxt_thread_time.c:112`). A wait of 1 ms returned at once. The
prototype makes the deadline from `clock_gettime()`. VERIFIED (run: before
the change a cell with a flush interval of 1 ms made as many `writev()` calls
as with 0).

### 6.3 Drop with a free disk

The ring of a router thread is 64 KiB in the prototype. With 4 router
threads at 70,000 records/s each it is full after 12 ms of text records, or
after 2.5 ms of PR 196 records of 370 bytes. When the writer thread gets no
CPU for that time, records are dropped although the disk is free.

Lost records for each cell of about 900,000 requests, 4 router threads,
"drop", ring of 64 KiB, all cells of all runs. VERIFIED (run,
`out/table/*.txt`):

| Version of the prototype | Text records, 75 bytes | JSON records, 200 and 370 bytes |
| --- | --- | --- |
| 1: wake for each iteration | 748, 3297, 204, 568 | - |
| 2: the same; and flush interval 1 ms | 1486, 1933; and 177, 1179 | - |
| 3: 1 ms, and help if the mutex is free | 0, 8112, 0, 158, 0, 0, 0, 0, 0, 0, 0, 0 | 0, 1576, 3664, 5818 |
| final: help with a wait of 2 ms for the mutex | 0 in 11 cells, 11 in one | 0, 329, 2, 0 |

The final version lets a router thread with a full ring wait up to 2 ms for
the mutex of the log and then write its own ring, without waiting for the
destination. A thread whose wait failed does not wait again until the writer
has moved. Comparison, 4 threads, alternated, `TAG=d ... LOADS="ret:4"
scripts/table.sh 4 3`. VERIFIED (run):

| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU of the log, ns/request (paired with sync) | Lost |
| --- | --- | --- | --- | --- | --- | --- |
| static, 4 threads | version 3, ring 64 KiB | 3 | 335995 (314486 to 342924) | 6371 | -1148 (-1479 to -663) | 158 |
| static, 4 threads | final, ring 64 KiB | 3 | 330682 (319312 to 332520) | 6509 | -1010 (-1156 to -994) | 0 |
| static, 4 threads | final, ring 256 KiB | 3 | 319863 (317321 to 339606) | 6564 | -927 (-1424 to -884) | 0 |
| static, 4 threads | final, ring 1 MiB | 4 | 317621 (283872 to 332635) | 6635 | -1092 (-1206 to -81) | 0 |
| static, 4 threads | version 3, ring 64 KiB, second cell | 4 | 321290 (309846 to 328266) | 6825 | -673 (-956 to -644) | 0 |
| static, 4 threads | final, ring 64 KiB, second cell | 4 | 326760 (262800 to 337895) | 6343 | -1336 (-1356 to -1057) | 11 |
| static, 4 threads | async, wait | 4 | 332163 (322679 to 340505) | 6318 | -1198 (-1504 to -1133) | 0 |
| static, 4 threads | sync | 3 | 294177 (281003 to 296152) | 7519 | - | 0 |

A ring of 256 KiB lost 677 records in one of 5 cells, a cell in which
other jobs used 1.6 CPUs. A ring of 1 MiB lost nothing in 4 cells.

This is not enough data to say that the last change removes the loss. It
says that the loss follows the load of the machine, that it goes down with
each step, and that it is not zero. A larger ring is the other half of the
answer; see the open decisions.

### 6.4 The full buffer: a reader of a FIFO that starts late

The log path is a FIFO. A process holds it open and reads nothing for 2
seconds, then reads all. A client sends 20,000 requests on 4 connections.
Main opens the log with `O_NONBLOCK` (`src/nxt_file.c:19`), so on master a
`write()` to a full pipe fails with EAGAIN and the record is lost and
counted; the router does not wait. `scripts/fifo_all.sh 20000 2`. VERIFIED
(run):

| Mode | Answers before the reader started | Records the reader got | Lost, from `/status` | Got + lost |
| --- | --- | --- | --- | --- |
| master | 20,000 | 880 | 19,120 | 20,000 |
| prototype sync | 20,000 | 880 | 19,120 | 20,000 |
| batch | 20,000 | 876 | 19,124 | 20,000 |
| async, drop, ring 64 KiB | 20,000 | 1,676 | 18,324 | 20,000 |
| async, drop, ring 1 MiB | 20,000 | 14,916 | 5,084 | 20,000 |
| async, wait, ring 64 KiB | 1,595 | 20,000 | 0 | 20,000 |
| async, drop, records of 290 bytes | 20,000 | 414, all whole | 19,586 | 20,000 |

880 records of 75 bytes are the 64 KiB of the pipe. The asynchronous mode
adds the ring of the router thread to that. "wait" loses nothing, and the
requests stop until the reader reads: the last answer came 3.1 s after the
start.

With 80,000 requests and a reader that starts after 1 second the requests go
on after the gap, and the marker is written. VERIFIED (run,
`out/fifo-2.txt`): master lost 21,854 and wrote one marker `#freeunit: lost
21854 record(s)`; async with drop lost 19,656 with one marker of 19,656; with
wait nothing was lost.

In the asynchronous mode the writer thread handles EAGAIN with `poll()`, and
it does not hold the mutex of the log while it waits. A write to a pipe can
stop inside a record. Then only the rest of the same ring may be written
next (`log->mid`), so the records in the pipe are whole.

### 6.5 Rotation, reconfiguration, exit

`scripts/life_all.sh <case>`, 4 router threads. VERIFIED (run,
`out/life-1.txt`, `out/life-2.txt`, `out/full-1.txt`, and
`out/final-check.txt` for the final version):

| Case | master | sync | async | batch |
| --- | --- | --- | --- | --- |
| Two rotations (rename, SIGUSR1) under 300,000 requests/s: records + lost - answers | 120 | 120 | 120 | 120 |
| the same: lines that are not whole, in the three files | 0 | 0 | 0 | 0 |
| The configuration loses the log, then gets another path: router alive, the first file closed, torn lines | yes, yes, 0 | yes, yes, 0 | yes, yes, 0 | yes, yes, 0 |
| SIGQUIT to main under 16 clients: answers that have no record | 0 | 0 | 0 to 3 of 23,000 | 0 |
| SIGTERM: the same | 0 | 0 | 0 to 4 | 0 |
| SIGKILL of the router: the same | 0 | 0 | 1 to 6; 332 with a flush interval of 0.2 s | 0 |
| One request on an idle server: delay of the record, median and maximum, ms | 0.03, 0.11 | 0.02, 0.05 | 0.03 to 0.16, 2.33 | 0.02, 0.06 |
| Full disk (`/dev/full`), 20,000 requests: answered, lost | 20,000, 20,000 | 20,000, 20,000 | 20,000, 20,000 | 20,000, 20,000 |

The column "async" has the range over versions 2, 3 and the final one. The
final version alone, one run: rotation 120 and no line that is not whole;
reconfiguration as in the table; SIGQUIT 0, SIGTERM 2, SIGKILL 6 answers
without a record of about 22,000; idle delay 0.16 ms median, 0.22 ms
maximum; full disk 20,000 answered and 20,000 lost with 2 warning lines; the
same bytes in `equiv_test.py`.

## 7. The design

### 7.1 The path of a record

1. Decide. `nxt_http_request_close_handler()` checks the bit of the route
   (`r->log_off`), then the `if` condition. Nothing else runs for a request
   that is not logged.
2. Build. The record program of the configuration (section 4.1) writes the
   bytes of one record into the scratch buffer of the thread. No lock.
3. Buffer. The record is copied to the ring of this thread for this log.
   The ring has one producer and one consumer, two byte counters `tail` and
   `head` that only grow, and no lock. A copy is 8 to 14 ns.
4. Publish. Once in an iteration of the event loop, after the work queues are
   empty and before the poll, the engine calls
   `nxt_router_access_log_flush()`. It stores the new `tail`. This is the
   only moment when the router thread can make a system call for the log,
   and it makes one only to wake a writer that sleeps without work.
5. Write. One writer thread in the router process takes what the rings have
   published: one `writev()` for a ring, whole records only. It sleeps for
   the flush interval between two passes. It owns the retries, the wait for a
   pipe, the repair of a torn line, the marker of the lost records, the
   reopen and the close.
6. Count. `written` and `lost` are in `/status`.

The hook in the engine is two fields, `log_pending` and `log_flush`
(`src/nxt_event_engine.h`), and four lines in `nxt_event_engine_start()`.

A thread that has records in a ring that it has not published holds a
reference to the log. So when the last configuration drops a log, all its
records are published, and the writer thread can write them, close the file
and free the log.

A thread finds its ring by the id of the log, a number that is never used
twice, in one thread-local slot. A pointer would match a new log at the same
address.

### 7.2 Names of the settings

Proposed, and used by the prototype:

| Setting | Values | Default | Meaning |
| --- | --- | --- | --- |
| `access_log.write` | `"async"`, `"sync"` | `"async"` | `async`: router threads fill buffers, a writer thread writes them. `sync`: one `write()` for each record before the request ends, as in 1.37 |
| `access_log.on_full` | `"drop"`, `"wait"` | `"drop"` | what a router thread does when its buffer is full. `wait` is for an audit log: requests stop until the destination takes data |
| `access_log.buffer_size` | 4096 to 16777216 | 65536 in the prototype | bytes for one router thread and one log. It is also the largest record |
| `access_log.flush_interval` | seconds, 0 to 60 | 0.001 | how long the writer lets records collect. A record on an idle server is written at once |
| `"access_log": false` in a route action | boolean | not set | no record for a request that this action handles |

`write` and `on_full` are two settings and not one, because `on_full` has no
meaning for `sync`; the validator must refuse that pair. One setting with
three values, `"mode": "drop" | "wait" | "sync"`, is the alternative. I
propose the two settings: a later value such as a bounded wait fits
`on_full` and not a mode.

The prototype checks only the types in the validator. The router refuses a
wrong value when it applies the configuration. The product must refuse it in
the validator.

`"write": "batch"`, `"write": "inline"` and `"compiled"` are switches of the
prototype for the measurement. They are not proposed.

### 7.3 The switch for a route

`{"match": {"uri": "/health"}, "action": {"return": 200, "access_log":
false}}`. It is a member of every action, next to `rewrite` and
`response_headers` (`nxt_conf_vldt_action_common_members`,
`src/nxt_conf_validation.c:888`).

- The action sets a bit of the request when the route selects it
  (`nxt_http_route_handler()`).
- The last action that has the member decides. So a route that a `pass`
  leads to can switch the log on again with `true`.
- A request that reaches no action, a 400 for a bad request line for
  example, is logged.
- Not done in the prototype: the action in `fallback` of `share` does not go
  through the route handler, so its member has no effect.

Others do the same: nginx has `access_log off` in a location and `if=`,
Caddy has `log_skip` for a route, HAProxy has `http-request set-log-level
silent` (`locks/REFERENCES.md`).

### 7.4 What happens when

"Tested" refers to sections 6.4 and 6.5.

| Event | Behaviour of the prototype in `async` | Tested |
| --- | --- | --- |
| The ring is full | The thread publishes, tries to write its ring itself without waiting for the destination, then `drop`: the record is not written, `lost` grows, the thread remembers the count. `wait`: the thread sleeps on a condition until the writer has made space | yes |
| The first record after a drop | The thread puts `#freeunit: lost N record(s)` into its ring before the record, so the marker is where the records would have been in the stream of that thread | yes |
| Idle engine | The record is published before the engine sleeps. The writer, asleep without work, is woken at once: 0.03 to 0.16 ms median. In the middle of a flush interval the record waits for its end: at most the interval plus the time to get a CPU, 2.3 ms seen with 1 ms | yes |
| SIGUSR1 | Main opens the new file and sends the descriptor. The main thread of the router stores it in the log and wakes the writer; it does not wait for a `write()`, as master does. The writer first writes all that is published to the old file, then `dup2()`. Records that a thread has not published go to the new file | yes |
| The configuration removes the log | The last reference sets `closing`. The writer writes the rest, closes the file and frees the log | yes |
| SIGQUIT, SIGTERM | `nxt_runtime_exit()` asks the writer for a last pass and joins it. Records that a router thread built in its running iteration and did not publish are lost: 0 to 4 of 23,000 in the tests. A pipe that takes nothing is given 1 second | yes |
| SIGKILL | What is in the rings is lost: at most the traffic of one flush interval plus one iteration | yes |
| Partial write | The writer writes the rest. On a pipe it waits with `poll()` and without the mutex, and no other ring is written before the rest of this one. An error other than EAGAIN ends the buffer: the records after the last written newline are counted as lost, and the next `writev()` starts with the newline of the torn line and the marker | pipe: yes. error after a part: no |
| Full disk | Each `writev()` fails with ENOSPC, the buffer is counted as lost, the router does not spin, one warning in a second | yes, `/dev/full` |
| Slow or stopped reader of a pipe | The writer waits. The rings fill. Then as "the ring is full" | yes |

When a record is dropped, and how it is counted:

| Cause | Where it is counted | Marker |
| --- | --- | --- |
| The ring is full and `on_full` is `drop` | `lost`, at once, by the router thread | in the ring of that thread, before its next record |
| The record is larger than the ring | `lost` | the same |
| The record could not be built (no memory, njs threw) | `lost` and `pending`, as in master | by the writer, before the next buffer |
| The write failed | `lost` and `pending`, by the writer: the newlines in the part that was not written | by the writer, before the next buffer |
| Exit or kill with records in the rings | not counted, the process is gone | none |

A warning goes to the error log once in a second, as in master.

`lost` should be split in `/status` into "dropped, the buffer was full" and
"lost, the write failed". An operator does different things for the two: a
larger buffer, or a look at the disk.

### 7.5 What the product needs and the prototype does not have

- At the exit, a flush request to each engine and a wait for the answers,
  before the last pass of the writer. That closes the loss of 0 to 4
  records.
- A ring is freed with its log. It must be freed with its thread too, when
  `listen_threads` goes down.
- `access_log->fd` is read by the writer and set by the main thread without
  a lock. It is set before any record exists, but it must be an atomic.
- The counters use `nxt_atomic_t` and `uint64_t`: correct on 64 bits only.
- One writer thread serves all logs. A destination that stands still stops
  the other logs too. One writer for each destination is the safe form.
- On a pipe that other processes also write, a `writev()` of more than
  PIPE_BUF bytes can be mixed with their lines. The file sink must write at
  most PIPE_BUF bytes in one call when the destination is a FIFO, cut at the
  end of a record.
- The help of the router thread (section 6.3) uses `pwritev2()` with
  RWF_NOWAIT so that it never waits for a disk. ext4 does not support
  RWF_NOWAIT for a buffered write (`scripts/nowait.c`: "Operation not
  supported" on ext4 and on overlayfs, kernel 6.18). VERIFIED (run). On such a
  file system the prototype falls back to a plain `writev()`, which can wait.
  The product must decide: no help there, or accept that wait.
- `pthread_mutex_timedlock()` does not exist on macOS. The prototype helps
  there only when the mutex is free.
- The C test `src/test/nxt_router_access_log_test.c` was not built with the
  prototype. `nxt_router_access_log_get()` keeps its signature and gives a
  `sync` log, so the test should pass as it is. GUESS.

## 8. The pull requests

### 8.1 What merges with what

`git merge-tree` in a scratch repository, heads `dd880a10` (196),
`8eeba3c0` (954), `960edc2f` (792), `aff3a733` (778), master `6c39190c`.
VERIFIED (run):

| Merge | Result |
| --- | --- |
| master + 196 | clean |
| master + 954 | clean |
| master + 954 + 196, both orders | clean |
| master + 778 | conflict in `.github/workflows/build-test.yml` only |
| master + 196 + 778 | conflict in `src/nxt_router_access_log.c` too |
| 792, as the diff of its one commit, on master | applies |

Conflicts that a merge does not show:

- 196 and 778 both add a static function `nxt_router_access_log_redact()` to
  the same file, with different arguments and a different job: 196 redacts
  the values of signature keys in the query, 778 replaces a credential
  variable in a format. VERIFIED (read both diffs).
- 778 redacts by a rewrite of the format string. `"format": "json"` of 196
  has no format string. Its field set has no credential header, but it has
  the referer, which can carry a token in its own query, and 196 says "the
  referer is not redacted". And `"log_credentials": true` of 778 does not
  switch off the query redaction of 196. One rule for both is missing.
- 196 has `attr[NXT_ACCESS_LOG_ATTRS]` with 16 places and writes exactly 16
  attributes; `nxt_router_access_log_str()` and `nxt_router_access_log_int()`
  do not check the bound. The description lists 5 attributes "not written
  yet". The first one that is added writes past the array on the stack.
  VERIFIED (read `dd880a10`).
- 196 adds `nxt_conf_set_member_number()` to the configuration library for
  one caller. With a record builder it has no caller.
- 792 checks the bound after the record is built and printed in the pool of
  the request. With a builder the bound is checked while the bytes are
  written.

### 8.2 What blocks batching

In 954 (`src/nxt_log_sink.h` at `8eeba3c0`). VERIFIED (read):

1. `write(sink, record, length)` carries one record.
2. The file sink keeps "at most three `write()` calls for a record". The
   bound exists so that a router thread holds the mutex for a bounded time.
   A writer thread has no such need, and for a pipe it is wrong: it must
   wait for the reader.
3. "The sink must not block indefinitely" is a rule for a call from a router
   thread. The place where a block is allowed is what the design needs.
4. `sink_ctx` points at `access_log->fd`, so that the `dup2()` of a reopen
   is seen by the sink. That shares the descriptor between the main thread
   of the router and the thread that writes.
5. `flush` has no caller and no rule for when it is called.

Outside 954:

6. The marker and the repair are written by the router thread of the next
   record, under the mutex (`nxt_router_access_log_record()`,
   `src/nxt_router_access_log.c:430`). With a writer they belong to the
   writer.
7. The C test drives `nxt_router_access_log_test_record()` and reads a pipe
   after each step. It needs the `sync` mode to stay.

### 8.3 The changed interface

```c
#define NXT_LOG_SINK_VERSION  2u

/* A router thread may call writev(): it never waits, see "wait" below. */
#define NXT_LOG_SINK_NOWAIT   0x01
/* One record for each call: a datagram, a message queue. */
#define NXT_LOG_SINK_RECORD   0x02

typedef struct nxt_log_sink_s  nxt_log_sink_t;

struct nxt_log_sink_s {
    uint32_t    version;
    const char  *name;
    uint32_t    flags;

    /*
     * The largest number of bytes for one writev(); 0 is no limit.  PIPE_BUF
     * for a pipe that other processes write too, the datagram size for a
     * datagram.  The writer cuts at the end of a record.
     */
    size_t      max_write;

    void        *(*open)(nxt_mp_t *mp, const nxt_conf_value_t *conf);
    void        (*close)(void *sink);

    /*
     * Write whole records.  The iovec holds one or more complete records,
     * each with its newline; a record can lie across two elements.
     *
     * Returns the number of bytes taken, from 0 to the whole length.  A
     * count below the whole length has a defined errno.  EAGAIN means "no
     * more now": nothing is lost, the caller keeps the rest and calls again
     * with it, and with nothing else before it.  Another errno ends the
     * batch: the caller counts the records after the last byte taken as
     * lost, and it adds the newline of a torn line to its next batch.
     *
     * wait == 0: do not sleep.  wait != 0: the call is on the writer thread
     * and may sleep for up to "wait" milliseconds for the destination.
     * The retries inside that time are the business of the sink.
     *
     * The sink does not keep the buffers and does not call the access log.
     */
    ssize_t     (*writev)(void *sink, const struct iovec *iov, int niov,
                          nxt_msec_t wait);

    /*
     * The writer thread calls it after a pass that wrote something, when
     * the log is configured to sync.  NULL: nothing to flush.
     */
    int         (*flush)(void *sink);

    /*
     * A new descriptor for the same destination, after SIGUSR1.  The writer
     * thread calls it between two batches; the sink owns the descriptor
     * from then on.  NULL: the destination has no file to reopen.
     */
    int         (*reopen)(void *sink, nxt_fd_t fd);
};
```

Changes against 954: a batch in place of a record; EAGAIN as "keep the rest"
and not as a loss; a wait that the caller bounds in place of a count of
calls; `reopen` in the table, and the sink owns its descriptor; `flush` has a
caller; two flags and `max_write` so that the writer knows how to cut. The
torn-line rule of 954, "the caller owns the whole-record invariant", stays.

The file sink of 954 becomes: `writev()` in a loop until all is written or
an error; for `wait != 0` and EAGAIN, `poll()` for the rest of the time.

### 8.4 How the parts fit, and the order

| Step | What | Size | Depends on |
| --- | --- | --- | --- |
| 1 | The route switch `"access_log": false` | S | nothing. About 40 lines with the validator |
| 2 | 778, redaction, after a rebase of the workflow file | S | nothing. Decide the rule for the referer and the query first |
| 3 | The emission: rings, the hook in the engine, the writer thread, `write`, `on_full`, `buffer_size`, `flush_interval`, `written` in `/status`, reopen and close by the writer, the flush at exit | M | nothing. The text format gains at once |
| 4 | 954 on top of step 3 with the interface of 8.3. The file sink is the back end of the writer | S | 3 |
| 5 | The record builder for the object format, with the escape function and the frozen vectors of freeunit-exp issue 70 as its C test. Same bytes | M | nothing in the interface; easier after 3 |
| 6 | 196 on the builder: the fixed record, typed values, 792 as the bound inside the builder with a setting | M | 5, and the names of freeunit-exp issue 214 |
| 7 | stdout as a sink, the configuration shape for a destination, the PIPE_BUF rule | M | 4 |
| 8 | The syslog module and the loader | L | 7 |
| 9 | The JSON error log | L | 5 for the escape function; its own writer, see below |

If 196 must land before step 5, it can: the output of the builder is the
same bytes, and `scripts/equiv_test.py` is the proof to keep. The cost until
step 5 is 2.0 µs for one record in place of 0.34 µs. Two changes to 196
before that: the bound check of `attr[]`, and a name for its redaction
function that 778 does not use.

954 should not land before step 3 as it is. It would fix version 1 of the
table with a call for one record, and a module written against it would have
to be changed.

The loss counter of pull request 791 stays. It gets `written` beside it,
and the split of 7.4.

The OpenTelemetry names (freeunit-exp issue 214) touch only the builder
program of step 6, and the marker: see gap 1 below.

The error log is a different problem and should not share the writer. Each
process writes it, and it is the place where a failing access log reports.
It can share the escape function and the record program. Its lines are
short, so one `write()` of at most PIPE_BUF bytes for a line stays right.

## 9. Gaps that the material does not raise

I read the 14 saved pull requests and issues. These points are in none of
them.

1. The loss marker is not JSON. `#freeunit: lost N record(s)` in a log of
   JSON lines is a line that a strict reader refuses: the `json_parser` of the
   OpenTelemetry Collector, Vector, the `json` stage of promtail. For the
   JSON formats the marker must be a record, for example
   `{"timestamp":"...","severity_text":"warn","severity_number":13,"event.name":"unit.access_log.lost","unit.access_log.lost":21854}`.
   The text formats keep the comment line.
2. A writer thread loses records when the CPUs are busy, with a free disk
   (section 6.3). The papers on other servers do not say it: Envoy has no
   bound by default, tracing-appender is lossy and says so. A ring size that
   is right for a text record is too small for a JSON record five times
   longer.
3. A wake of the writer for each iteration costs more than the `write()` it
   replaces (section 6.2). The flush interval is a part of the design and
   not an option on top.
4. `nxt_sem_wait()` and `nxt_thread_cond_wait()` cannot wait for less than
   the rest of the second (section 6.2). The natural way to write the writer
   thread in this code base runs into it.
5. ext4 has no RWF_NOWAIT for a buffered write. So "a router thread never
   waits for the disk" is true only for a design where a router thread never
   writes a regular file. Any form of help by a router thread gives a part of
   that up.
6. A batch of more than PIPE_BUF bytes to a pipe is not atomic. Today each
   record is one `write()`, and a record below 4096 bytes cannot be mixed
   with the line of another process on the same pipe. With batches it can,
   when stdout and stderr of a container are one pipe. The record bound of
   PR 792, 4096 with the newline, is exactly PIPE_BUF on Linux; the two
   belong together.
7. The order in the file changes. Records of one thread stay in order.
   Records of two threads are mixed in blocks, so the timestamps in the file
   go back by up to the flush interval. `$time_local` has a resolution of a
   second and hides it; the millisecond timestamp of PR 196 shows it.
8. `timestamp` of PR 196 is the time when the record is built, the end of
   the request. `unit.request.duration` has millisecond steps and is `0.000`
   for every request of the static load here. The OpenTelemetry convention
   for the duration is seconds as a double; microsecond steps cost nothing in
   a builder.
9. `server.address` of PR 196 is the Host header as the client sent it, with
   the port if there is one. The convention has `server.port` apart.
10. `"wait"` turns a slow destination into a slow server by design. While a
    router thread waits, its timers do not run, its idle connections are not
    closed, and the answers of the applications collect in shared memory. A
    bounded wait, `"on_full": {"wait": 5}`, may be what an audit log wants.
11. The switch for a route is off or on. HAProxy and Envoy can also log
    errors only, or one request in N. With a builder these are cheap. A
    second log for some routes is not possible with one global `access_log`.
12. `/status` shows the counters of the log of the current configuration
    only (`nxt_router_status_handler()`, `src/nxt_router.c:2539`). A log
    that an old configuration still writes is not shown, and a change of the
    path starts the counter at 0. VERIFIED (read; seen in the reconfiguration
    test: 5 markers in the first file and `lost` 0).
13. The memory. Rings are made at the first record of a thread, one for a
    thread and a log. With `listen_threads` equal to the CPU count, 64 CPUs
    and 1 MiB each are 64 MiB. The default must be chosen with that product
    in mind.
14. A newline inside the text of a format, `"format": "a\n$status"`, makes a
    record of two lines. The count of lost records by newlines is then wrong,
    and so is any bound by line. The validator should refuse a control byte
    in the literal text of a format.
15. Docker cuts a line of more than 16 KiB into parts (`json-file`). The
    ceiling of 1 MiB of PR 792 is above that. GUESS: from the Docker
    documentation as I remember it, not checked here.

## 10. Defects in master

1. The comment and the contract say that the descriptor blocks; it does
   not. `src/nxt_router_access_log.c:467` says "The descriptor is blocking,
   so a short write is rare", and the writer contract of freeunit-exp issue
   70 recommends "blocking fd on a full pipe". Main opens the log with
   `O_NONBLOCK` (`nxt_file_open()`, `src/nxt_file.c:19`, called from
   `src/nxt_main_process.c:3991`). Scenario: `access_log` is `/dev/stdout`
   or a FIFO, the collector stops for 2 seconds at 10,000 requests/s. Master
   answers all requests and loses all records after the first 64 KiB: 19,120
   of 20,000 in the test of section 6.4. The loss is counted and marked. It
   is a defect of the comment and of the contract, and a behaviour that an
   operator of a container does not expect. VERIFIED (read and run).
2. `/status` loses the count of an old log (gap 12). Scenario: the disk is
   full, 500 records are lost, the operator changes `access_log.path` to
   another disk; `lost` is 0 again, and the 500 are in no counter. VERIFIED
   (read).
3. The reopen waits for a write on the main thread of the router
   (`nxt_router_access_log_reopen_ready()`,
   `src/nxt_router_access_log.c:1091`). The code says that the wait is
   accepted. Scenario: the log is on a file system that stands still, NFS for
   example; SIGUSR1 arrives; the main thread of the router waits on the
   mutex, and from then on the router applies no configuration and answers
   no `/status`. Known and accepted for a wait of three calls; with a disk
   that stands still it has no bound. VERIFIED (read), not run.
4. Timed waits of less than a second return at once (gap 4). The only caller
   in master is the thread pool, with a timeout of many seconds, so nothing
   fails today. VERIFIED (read; the effect was seen in the prototype).
5. In PR 196, not in master: the array of 16 attributes with no bound check
   (section 8.1).

Not defects, checked: the reuse of a log by its path, the hold of a log
during a reopen, and the release of a log while another thread writes it. A
request holds its configuration, and the configuration holds the log, until
after the record is written (`nxt_http_request_close_handler()`,
`src/nxt_http_request.c:1286` and 1314). VERIFIED (read).

## 11. Open decisions for the maintainer

1. The size of the ring. 64 KiB lost records on a busy machine, and a JSON
   record is 3 to 5 times longer than a text record. I propose 256 KiB as
   the default and the rule "at least 4 times the record bound". 256 KiB is
   not proved: it lost records in one disturbed cell of 5.
2. May a router thread write its own ring when the writer is late? It is
   what keeps "drop" for the case that the destination takes no data. On
   ext4 it can wait for the disk. Without it, expect section 6.3.
3. The flush interval: 1 ms by default. It is the bound for "how late", and
   with the ring size it is the bound for what SIGKILL loses.
4. One setting or two for `sync`, `drop`, `wait` (section 7.2).
5. Does `sync` stay? I propose yes: the tests need it, and it is the only
   mode that loses nothing at SIGKILL.
6. Does "batch" become a mode? It was as cheap as "async" here, it needs no
   thread, and it loses nothing with a free disk. It waits for a slow file,
   as master does, but once in an iteration and not once for a record. nginx
   works this way. I do not propose it, because the decision is that requests
   do not wait.
7. The marker for JSON formats (gap 1).
8. `lost` in `/status`: one number or two (section 7.4), and the counters of
   an old log (gap 12).
9. One rule for the redaction of the referer and of the query, for 196 and
   778 together.
10. The last action with the member decides the route switch. The other
    choice is "off wins".

## 12. What I could not establish

- A clean comparison of "async" and "batch", and of ring sizes. The A/A
  difference of two equal cells was 2 to 9 % in the median and up to 24 %.
  Other jobs ran on the machine. Nothing below 10 % in requests/s in this
  report is a result.
- More than 4 CPUs. With one CPU for each router thread and one free for the
  writer, the asynchronous mode should be better than here. GUESS.
- The cost of the writer thread alone. It is inside "router CPU".
- A slow regular file. I had no device to slow down. The behaviour for a
  pipe is tested; for a disk that stands still it is read from the code.
- A write that fails after a part with an error other than EAGAIN. The code
  for it is in `nxt_alog_drain()`, with no test.
- Recovery after ENOSPC. `/dev/full` never recovers.
- The C tests and `test/test_access_log.py` with the prototype. Not run.
- TLS, HTTP/2, proxy, large bodies, njs formats. The njs path of the builder
  is written and was never run: the build has no njs.
- arm64, musl, FreeBSD, macOS. The prototype uses `__thread`,
  `pwritev2()`, `pthread_mutex_timedlock()` and 64-bit atomics.
- Why the first version of the writer cost so much with one thread. The
  number is measured, the reason is a guess.
- The JSON records with a ring larger than 64 KiB. With 64 KiB and 4 threads
  the final version lost 329 records in one of 4 cells.

## 13. Files

In `locks/alog-b/`:

| File | What |
| --- | --- |
| `report.md` | this text |
| `prototype.patch` | against `6c39190c`, `git apply` |
| `scripts/build.sh`, `cell.sh`, `round.sh`, `table.sh` | build, one cell, one group, the rounds |
| `scripts/tab.py`, `tab2.py`, `stages.py` | the tables |
| `scripts/load2.c` | the client, with latency |
| `scripts/st-patch.py`, `st-patch-proto.py`, `al-patch.py` | stage timers and the allocation counter |
| `scripts/ut.py`, `fifo_test.py`, `fifo_all.sh`, `life_test.py`, `life_all.sh`, `full_test.py`, `equiv_test.py` | the functional tests |
| `scripts/tsc.c`, `nowait.c` | cost of `rdtsc`; RWF_NOWAIT probe |
| `out/table/*.txt` | every cell of every run, raw. `t`: version 1, `u`: version 2, `v`: version 3, `w` and `d`: final version, `st` and `ps`: stage timers, `r`: builders |
| `out/fifo-*.txt`, `life-*.txt`, `full-1.txt`, `allocs.txt`, `stages.md` | raw results of the tests |
| `trees/` | the source copies |
| `gitscratch/` | the repository of the merge tests of section 8.1; `gitscratch.bad/` is a failed clone. Both can be deleted |

The container `alog-b` holds the builds in `/w`. It is stopped, not
removed: `docker start alog-b`.
