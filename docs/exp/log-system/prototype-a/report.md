# Access log: cost, design, order of landing

Status: study with a prototype. Code base: master `6c39190c`. Date: 2026-12-26.

Each claim is marked. **VERIFIED** means a file and line, or a run in this report. **GUESS** means neither.
Line numbers are those of `6c39190c`, or of the pull request that is named.

## 1. Result

- **Write in one writer thread, from one ring for each router thread. Compile the format once.** With this, the cost of a text record cannot be measured any more (less than about 200 ns of CPU, inside the noise). A JSON record costs 300 to 550 ns in the mode table.
- Master costs about 650 ns for a text record with 1 thread and about 2,500 ns with 4 threads. An object record costs about 7,100 ns with 4 threads, and PR 196 about 7,000 ns.
- Requests/s with 4 threads, master and then the prototype: text 226,000 and 307,000. Object 154,000 and 302,000. `"json"` 154,000 (PR 196) and 313,000. Without a log: 304,000 to 329,000.
- The CPU is not the main reason. With a stopped disk, master answered 22 requests in 2 seconds and `/status` waited. The prototype answered all 8,000, with a longest wait of 4 ms.
- With a healthy disk async-drop lost 0 of 18.9 million records. In each run of the mode table, written + dropped = answers.
- The price: at SIGKILL or a crash up to one tick of records is lost, 60 to 878 at 130,000 requests/s. Master loses none.
- **PR 954 must change before it is merged.** One record for each call, and "a short count is a lost record", make batches impossible. Section 8.2 has the new contract.
- **PR 196 and PR 778 define the same function name with two meanings.** Rename before the second one lands.
- Four defects are on master today and are small. The one that users can meet: a response header with `$body_bytes_sent` makes the log write 0 (section 10).
- The switch for a route is 50 lines, independent, and can land first.

## 2. Method

- Machine: 4 CPUs (Xeon 2.1 GHz, a virtual machine), Linux 6.18, ext4. The load client runs on the same 4 CPUs.
- Build: `-g -O2 -fno-omit-frame-pointer`, no debug, in a container, as `run2.sh` does.
- Load: 3 client threads with 40 keep-alive connections each. A request has a browser user agent, a referer, a cookie and a query. A text record is 246 bytes, an object record is about 500, a PR 196 record is 635.
- With 1 router thread the server is on CPU 0 and the client on CPUs 1 to 3. With more threads nothing is pinned.
- The main number is **router CPU per request**: the run time of all threads of the router process (`/proc/PID/task/*/schedstat`) divided by the requests. The writer thread is included. Requests/s is shown too, but on 4 shared CPUs it also depends on the client.
- The modes alternate, and the order rotates in each round. `master` and `master-b` are the same binary: their difference is the noise floor.
- Each run also records CPU time that is not ours ("foreign"). A run with more than 30 percent of one CPU of foreign time is discarded. This rule was set before the final series.
- Each lock period of `measure.lock` was shorter than two minutes.

## 3. Mode table (DECISIONS.md)

One binary, switched by configuration. Median, and the range.

Discarded (foreign cpu over 30 % of one cpu): 1 of 160.

| Load | Mode | Runs | Requests/s | Router CPU, ns/request | p99, us | Written | Dropped | Sum exact |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static, 1 thread | off | 5 | 146,410 (137,931 to 154,674) | 6,685 (6,352 to 7,063) | 1,200 (1,070 to 1,420) | 0 | 0 | yes |
| static, 1 thread | master-off | 4 | 144,911 (141,464 to 159,723) | 6,766 (6,204 to 6,947) | 1,295 (1,020 to 1,720) | 0 | 0 | yes |
| static, 1 thread | route-off | 5 | 151,752 (83,023 to 156,878) | 6,458 (6,294 to 11,873) | 1,260 (940 to 3,260) | 0 | 0 | yes |
| static, 1 thread | sync | 5 | 140,525 (131,644 to 142,858) | 6,999 (6,892 to 7,461) | 1,390 (1,060 to 2,130) | 1,740,477 | 0 | yes |
| static, 1 thread | async-drop | 5 | 148,333 (147,565 to 151,973) | 6,582 (6,409 to 6,672) | 1,240 (1,060 to 1,430) | 1,866,615 | 0 | yes |
| static, 1 thread | async-wait | 5 | 144,696 (127,140 to 152,022) | 6,781 (6,510 to 7,648) | 1,340 (1,050 to 1,610) | 1,798,348 | 0 | yes |
| static, 1 thread | master | 5 | 133,325 (128,296 to 139,439) | 7,349 (7,041 to 7,676) | 1,300 (1,110 to 1,420) | 1,672,272 | 0 | yes |
| static, 1 thread | master-b | 5 | 133,355 (107,467 to 138,744) | 7,399 (7,120 to 9,217) | 1,430 (1,100 to 1,960) | 1,580,111 | 0 | yes |
| static, 4 threads | off | 5 | 305,634 (271,831 to 328,282) | 6,829 (6,132 to 7,144) | 3,860 (2,260 to 4,310) | 0 | 0 | yes |
| static, 4 threads | master-off | 5 | 302,594 (276,645 to 353,083) | 6,554 (5,994 to 7,120) | 3,510 (1,420 to 4,340) | 0 | 0 | yes |
| static, 4 threads | route-off | 5 | 318,540 (251,707 to 355,293) | 6,201 (5,742 to 7,747) | 3,600 (2,920 to 4,000) | 0 | 0 | yes |
| static, 4 threads | sync | 5 | 255,711 (234,276 to 320,106) | 8,401 (7,101 to 8,884) | 2,080 (1,110 to 2,470) | 3,340,087 | 0 | yes |
| static, 4 threads | async-drop | 5 | 307,231 (289,755 to 318,842) | 6,711 (6,314 to 7,318) | 3,440 (2,870 to 4,390) | 3,820,305 | 0 | yes |
| static, 4 threads | async-wait | 5 | 303,957 (291,719 to 333,140) | 6,901 (6,295 to 7,302) | 3,700 (1,790 to 4,070) | 3,863,257 | 0 | yes |
| static, 4 threads | master | 5 | 235,553 (193,333 to 276,550) | 9,050 (8,044 to 10,054) | 1,910 (1,320 to 3,960) | 2,978,214 | 0 | yes |
| static, 4 threads | master-b | 5 | 216,520 (202,050 to 281,625) | 9,312 (7,895 to 10,224) | 2,850 (1,330 to 3,100) | 2,824,728 | 0 | yes |
| static, 8 threads | off | 5 | 281,271 (232,339 to 292,656) | 7,943 (7,596 to 9,579) | 3,330 (3,190 to 3,430) | 0 | 0 | yes |
| static, 8 threads | master-off | 5 | 285,591 (234,495 to 291,282) | 8,002 (7,709 to 9,409) | 3,110 (2,850 to 3,780) | 0 | 0 | yes |
| static, 8 threads | route-off | 5 | 252,981 (240,995 to 298,876) | 8,472 (7,567 to 9,188) | 3,470 (2,620 to 3,710) | 0 | 0 | yes |
| static, 8 threads | sync | 5 | 244,698 (225,986 to 279,909) | 10,055 (8,844 to 10,789) | 2,050 (1,660 to 2,130) | 3,095,512 | 0 | yes |
| static, 8 threads | async-drop | 5 | 280,713 (260,428 to 321,430) | 8,132 (7,052 to 8,331) | 3,430 (2,870 to 4,000) | 3,563,407 | 0 | yes |
| static, 8 threads | async-wait | 5 | 271,934 (248,934 to 291,023) | 8,419 (7,781 to 9,323) | 3,520 (2,470 to 3,730) | 3,385,264 | 0 | yes |
| static, 8 threads | master | 5 | 237,424 (198,010 to 256,361) | 10,244 (9,392 to 11,654) | 2,100 (1,840 to 3,600) | 2,884,116 | 0 | yes |
| static, 8 threads | master-b | 5 | 221,988 (186,533 to 259,895) | 10,696 (9,448 to 11,778) | 2,520 (1,630 to 3,200) | 2,797,767 | 0 | yes |
| Python, 4 threads | off | 5 | 120,733 (107,962 to 133,143) | 14,227 (13,232 to 16,397) | 4,050 (3,010 to 4,720) | 0 | 0 | yes |
| Python, 4 threads | master-off | 5 | 125,468 (85,272 to 129,004) | 14,100 (13,537 to 17,760) | 3,900 (3,460 to 6,780) | 0 | 0 | yes |
| Python, 4 threads | route-off | 5 | 116,840 (94,694 to 134,798) | 15,335 (13,125 to 16,799) | 4,100 (3,260 to 5,780) | 0 | 0 | yes |
| Python, 4 threads | sync | 5 | 108,343 (99,100 to 114,784) | 16,262 (15,444 to 17,367) | 4,090 (4,080 to 5,290) | 1,345,171 | 0 | yes |
| Python, 4 threads | async-drop | 5 | 113,085 (109,187 to 138,283) | 15,447 (13,148 to 16,190) | 4,410 (2,790 to 5,040) | 1,475,181 | 0 | yes |
| Python, 4 threads | async-wait | 5 | 114,398 (108,101 to 136,493) | 14,638 (13,261 to 15,901) | 4,320 (2,690 to 5,680) | 1,476,718 | 0 | yes |
| Python, 4 threads | master | 5 | 114,856 (92,540 to 127,927) | 15,533 (14,249 to 19,268) | 3,760 (2,820 to 4,760) | 1,405,010 | 0 | yes |
| Python, 4 threads | master-b | 5 | 105,441 (84,014 to 117,775) | 15,841 (14,837 to 20,174) | 3,910 (3,630 to 5,270) | 1,292,715 | 0 | yes |

The names that I propose, and that the prototype uses:

```json
"access_log": {"path": "/var/log/access.log", "format": "json", "buffer": 1048576, "overflow": "drop"}
"action": {"return": 200, "access_log": false}
```

- `buffer`: bytes for each router thread. Default 1 MiB. `0` means "sync": one `write()` for each request, as today.
- `overflow`: `"drop"` (default) or `"wait"`.
- `access_log` in an action: `false` or `true`.

What the table shows, and what it does not:

- **Noise.** `master` against `master-b` differs by 50 ns (1 thread), 260 ns (4), 450 ns (8) and 310 ns (Python) in the median, but single runs differ by 10 percent and more. Do not read a difference of a few hundred ns.
- **async against no log:** no difference can be shown with the text format, at any number of threads.
- **async against master:** about 800 ns less with 1 thread, about 2,400 ns less with 4 and 8 threads.
- **sync against master:** the same lock and the same `write()`, but the compiled plan. About 400 ns less with 1 thread. With more threads the lock hides the gain.
- **route-off:** no difference from no log that is larger than the noise.
- **async-wait against async-drop:** no difference, as long as the ring does not fill.
- **Python application:** the request costs 14,000 to 16,000 ns, and the modes are inside the noise. No claim.
- **p99:** higher for async than for master with 4 and 8 threads, and the same as without a log. The CPUs are full in all of these runs. No claim about latency from this table. The latency argument is the stopped disk in 6.2.

The same for the JSON formats:

Discarded (foreign cpu over 30 % of one cpu): 7 of 96.

| Format | Load | Mode | Runs | Requests/s | Router CPU, ns/request | Written | Dropped | Sum exact |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| json | static, 1 thread | off | 4 | 140,561 (83,408 to 156,422) | 7,016 (6,328 to 11,739) | 0 | 0 | yes |
| json | static, 1 thread | sync | 4 | 127,233 (113,651 to 134,420) | 7,738 (7,294 to 8,513) | 1,257,267 | 0 | yes |
| json | static, 1 thread | async-drop | 3 | 133,796 (124,707 to 141,147) | 7,324 (6,976 to 7,882) | 999,886 | 0 | yes |
| json | static, 1 thread | async-wait | 4 | 138,454 (124,970 to 138,855) | 7,130 (7,063 to 7,726) | 1,352,938 | 0 | yes |
| json | static, 1 thread | pr196 | 4 | 106,947 (99,682 to 112,413) | 9,253 (8,761 to 9,841) | 1,065,906 | 0 | yes |
| json | static, 1 thread | pr196-b | 4 | 109,086 (98,722 to 114,703) | 9,050 (8,579 to 9,897) | 1,079,943 | 0 | yes |
| json | static, 4 threads | off | 3 | 328,551 (301,960 to 335,410) | 6,418 (6,109 to 6,482) | 0 | 0 | yes |
| json | static, 4 threads | sync | 3 | 216,760 (188,206 to 221,630) | 9,386 (9,251 to 10,894) | 1,567,699 | 0 | yes |
| json | static, 4 threads | async-drop | 3 | 313,476 (293,890 to 324,019) | 6,969 (6,962 to 7,245) | 2,329,859 | 0 | yes |
| json | static, 4 threads | async-wait | 3 | 319,554 (270,279 to 330,004) | 6,615 (6,466 to 7,514) | 2,301,796 | 0 | yes |
| json | static, 4 threads | pr196 | 3 | 156,930 (133,252 to 164,574) | 13,567 (13,180 to 15,097) | 1,137,816 | 0 | yes |
| json | static, 4 threads | pr196-b | 3 | 151,006 (149,429 to 161,856) | 13,362 (13,160 to 13,675) | 1,156,636 | 0 | yes |
| object | static, 1 thread | off | 4 | 142,950 (121,967 to 152,035) | 6,854 (6,466 to 8,108) | 0 | 0 | yes |
| object | static, 1 thread | sync | 4 | 130,897 (121,567 to 135,480) | 7,517 (7,252 to 7,931) | 1,298,188 | 0 | yes |
| object | static, 1 thread | async-drop | 4 | 136,154 (114,351 to 147,068) | 7,216 (6,712 to 8,670) | 1,335,423 | 0 | yes |
| object | static, 1 thread | async-wait | 4 | 137,276 (131,386 to 145,993) | 7,127 (6,789 to 7,378) | 1,380,849 | 0 | yes |
| object | static, 1 thread | master | 4 | 87,516 (55,605 to 117,874) | 11,302 (8,427 to 17,807) | 872,190 | 0 | yes |
| object | static, 1 thread | master-b | 4 | 107,670 (81,840 to 116,861) | 9,161 (8,445 to 11,969) | 1,036,157 | 0 | yes |
| object | static, 4 threads | off | 4 | 306,696 (261,674 to 342,016) | 6,605 (5,978 to 7,647) | 0 | 0 | yes |
| object | static, 4 threads | sync | 4 | 234,150 (205,038 to 251,164) | 9,129 (8,573 to 10,279) | 2,312,711 | 0 | yes |
| object | static, 4 threads | async-drop | 4 | 301,933 (243,875 to 321,354) | 7,136 (6,362 to 8,529) | 2,925,538 | 0 | yes |
| object | static, 4 threads | async-wait | 4 | 289,707 (258,210 to 329,299) | 7,125 (6,433 to 7,980) | 2,920,541 | 0 | yes |
| object | static, 4 threads | master | 4 | 154,022 (132,675 to 173,708) | 13,714 (12,146 to 15,582) | 1,537,422 | 0 | yes |
| object | static, 4 threads | master-b | 4 | 153,742 (131,953 to 186,341) | 13,806 (11,284 to 14,843) | 1,565,707 | 0 | yes |

## 4. Where the time of one record goes

### 4.1 By subtraction

Router CPU, in ns for each request, above the run without a log. "Render" is a build that returns before the lock. "Lock" is a build that takes the lock and does not write.

| Cell | Runs | 1 thread, ns/request | above "off" | 4 threads, ns/request | above "off" |
| --- | --- | --- | --- | --- | --- |
| no log | 5/5 | 6,419 (6,334 to 6,906) | - | 6,435 (5,920 to 7,109) | - |
| text: render | 5/5 | 6,834 (6,654 to 7,907) | 415 | 6,636 (5,750 to 7,474) | 201 |
| text: + lock | 5/5 | 6,769 (6,613 to 6,988) | 350 | 7,050 (6,626 to 7,198) | 615 |
| text: + `write()` to /dev/null | 5/5 | 7,201 (6,792 to 8,609) | 782 | 7,221 (6,926 to 7,832) | 786 |
| text: file on tmpfs | 5/5 | 7,341 (7,032 to 8,658) | 922 | 8,346 (7,111 to 8,910) | 1,911 |
| text: file on ext4 (all) | 5/5 | 7,134 (7,038 to 8,229) | 715 | 8,880 (8,317 to 9,763) | 2,445 |
| object: render | 5/5 | 8,321 (8,014 to 8,667) | 1,902 | 8,564 (8,129 to 8,732) | 2,129 |
| object: + lock | 5/5 | 7,948 (7,917 to 10,324) | 1,529 | 8,321 (8,077 to 9,285) | 1,886 |
| object: file on ext4 (all) | 5/5 | 8,584 (8,377 to 10,854) | 2,165 | 13,218 (12,942 to 14,453) | 6,783 |
| PR 196: render | 5/5 | 8,030 (7,919 to 8,416) | 1,611 | 8,630 (8,265 to 9,724) | 2,195 |
| PR 196: + lock | 5/5 | 8,251 (7,987 to 8,404) | 1,832 | 9,078 (8,497 to 9,534) | 2,643 |
| PR 196: file on ext4 (all) | 5/5 | 8,825 (8,507 to 11,212) | 2,406 | 14,287 (13,963 to 15,144) | 7,852 |

### 4.2 By counters in the code

`rdtsc` marks in the log path, with the cost of the marks taken off. ns for each record.

| Phase | text, 1 thread | object, 1 | PR 196, 1 | text, 4 threads | object, 4 | PR 196, 4 |
| --- | --- | --- | --- | --- | --- | --- |
| take the variables | 228 | 542 | 478 | 365 | 962 | 811 |
| template: prepare, allocate | 18 | 167 | 49 | 41 | 215 | 112 |
| escape: scan | 87 | 64 | 4 | 109 | 32 | 4 |
| copy into the string | 56 | 75 | 19 | 91 | 120 | 35 |
| UTF-8 check | - | 135 | 132 | - | 126 | 137 |
| JSON object | - | 69 | 234 | - | 125 | 373 |
| JSON length | - | 574 | 857 | - | 698 | 992 |
| JSON print with escape | - | 410 | 572 | - | 530 | 712 |
| wait for the lock | 18 | 19 | 17 | 6,230 | 9,723 | 10,915 |
| repair, marker, unlock | 36 | 39 | 41 | 1,269 | 2,296 | 2,554 |
| `write()` | 479 | 592 | 710 | 1,068 | 2,069 | 2,112 |
| **sum** | **921** | **2,692** | **3,112** | **9,151** | **16,892** | **18,827** |

How to read both tables:

- The first table is CPU time. The second is wall time, so with 4 threads it includes the time in which the thread sleeps or has no CPU. That is why "wait for the lock" is 6 to 11 us there, while the CPU cost of the whole record is 2 to 8 us.
- The marks add 17 ns each, 24 to 99 for each record. This is taken off, but it leaves an error. The subtraction has another error: about 300 ns between runs. The two methods agree on the order of the parts. Do not use the last digits.

**One thread.**

- Text, about 900 ns: `write()` is half of it, taking the variables a quarter, escape and copy the rest. The lock is 2 percent.
- Object, about 2,200 to 2,700 ns: only about 600 ns are `write()`. The two passes that measure and print JSON byte by byte cost about 1,000 ns, the variables 540 ns.
- PR 196, about 2,400 to 3,100 ns: the same picture. The two JSON passes cost about 1,400 ns, because the record is longer. It avoids the template for each member, but it formats the date for each record.

**Four threads.** The lock and the `write()` under it are most of the cost: without the `write()` a record costs 0.6 us (text) and 1.9 us (object), with it 2.4 and 6.8 us. **VERIFIED**. The reason is probably the sleep and the wakeup of the waiting threads, and a longer `write()` for a longer record makes more threads wait. **GUESS**: the counters show the waiting time, not its cause.

With 4 threads the write to `/dev/null` adds little (786 ns in all), and tmpfs (1,911 ns) is nearer to ext4 (2,445 ns). So most of the cost is the copy to the page cache under the lock, not the disk. With 1 thread the three cannot be told apart.

## 5. What master does for one JSON record

Counted with a build that counts pool allocations inside `nxt_router_access_log_writer()` (`scripts/alloccount.py`), browser-like request, 11 members. **VERIFIED**

| Format | Build | Pool allocations | Bytes allocated | Record |
| --- | --- | --- | --- | --- |
| text (default) | master | 9 | 575 | 246 |
| object, 11 members | master | 35 | 1,803 | 492 |
| `"json"` | PR 196 | 13 | 1,594 | 635 |
| text | prototype | 0 | 0 | 246 |
| object, 11 members | prototype | 1 | 32 | 492 |
| `"json"` | prototype | 1 | 32 | 635 |

The one allocation of the prototype is `$request_id`.

The steps of master for each record (`src/nxt_router_access_log.c:707-796`): **VERIFIED**

1. Allocate a `nxt_conf_value_t` object with one entry for each member.
2. For each member, run the template: an array of parts, a hash insert for the variable cache (`src/nxt_var.c:204`), a string for each number or date, and a string for the result (`src/nxt_var.c:594`).
3. Scan the value for invalid UTF-8, byte by byte (`src/nxt_utf8.c:199`).
4. Copy name and value into the object.
5. Scan all names and all values again for the length (`src/nxt_conf.c:2756`).
6. Allocate the record, then scan and copy all names and values a third time (`src/nxt_conf.c:2793`), one byte at a time.

Known when the configuration is read, so it can be compiled once:

- the names, with their escape;
- all punctuation, the literal text of a template, `severity_text`, `severity_number`, the final `}` and newline;
- the handler of each variable, so no template and no hash at run time;
- the type of each value, so a number is printed into the record and needs no memory;
- the largest size of everything but the values;
- the redaction of a credential header (PR 778): the literal `REDACTED` becomes a part of the punctuation.

What stays for a request: take 5 to 11 pointers, add their lengths, and append.

## 6. The design

### 6.1 Three parts

```
request closes -> route switch, "if" -> collect values -> print into the ring of this engine
                                                              |  (one producer)
                                     writer thread  <---------+  (one consumer)
                                          |
                                     sink: file, pipe, later syslog
```

1. **Plan** (`src/nxt_access_log_format.c`). The format is compiled into operations: literal bytes, then a value with a type and an escape. One engine for the text format, the object format and `"json"`. A request makes two passes. The first takes pointers and bounds the size. The second prints. Nothing is copied twice.
2. **Ring** (`src/nxt_access_log_writer.c`). One ring for each engine and log. The engine prints the record straight into it. There is no lock on this path: one atomic add publishes the record.
3. **Writer thread.** One thread for all logs of the router. It writes at once when it was idle. While records come it writes every 10 ms, or earlier when a ring is a quarter full. So a busy server makes about 100 wakeups each second, not one for each request.

The rule that makes failures simple: **a record in the ring is never dropped.** A write that fails or ends early continues later at the same byte. A record can be lost only when it is added, and then it is exactly one record. So the counter is exact, and there is no torn line to repair.

### 6.2 Behaviour

All rows are runs of `scripts/behave.py`, unless marked. "Exact" means: records read + records counted as lost = answers.

| Event | Master | async-drop (default) | async-wait |
| --- | --- | --- | --- |
| Full buffer | no buffer | the new record is dropped, counted, and marked where it is missing | the request waits, its engine does not |
| Late reader of a FIFO: 3,000 requests, then the reader starts after 2 s | 304 read, **2,696 lost** | 3,000 read, **0 lost** | 3,000 read, 0 lost |
| The same with 20,000 requests | 304 read, 19,696 lost | 5,280 read, 14,720 lost, exact | 20,000 read, 0 lost; 5,319 answered before the reader came, longest wait 1.95 s |
| No reader at all, then SIGQUIT | 19,696 lost, exit at once | exit after 1.0 s; 14,719 counted, 4,993 named in an alert, 288 in the pipe: exact | exit after 1.0 s; 5,033 named in an alert, 286 in the pipe: exact |
| Full disk for a moment, 4,005 requests | 1,180 written, **2,825 lost**, one broken line | 4,005 written, **0 lost**, no broken line | the same |
| Stopped disk (`fsfreeze`) for 2 s, 8,000 requests, 4 threads | **22 answered** during the stop; `/status` waits 1.5 s | **8,000 answered**, longest wait 4 ms; `/status` in 1 ms; 2,326 dropped, exact | 8,000 answered, 0 dropped |
| Rotation: rename and SIGUSR1 56 times under load | exact, no broken line | exact, no broken line | exact, no broken line |
| 60 configuration changes under load (threads, buffer, overflow, sync and async), then the log is removed | exact (threads only) | exact; the file is closed after the removal | in the same run |
| SIGQUIT under load, 110,000 to 140,000 requests answered | 0 to 4 missing | 0 to 24 missing | 3 to 45 missing |
| SIGKILL of the router under load, about 130,000 requests/s | 0 missing (4 runs) | 60 to 878 missing (5 runs): at most 7 ms | 408 missing (1 run) |
| Partial write | tried 3 times, then the line is torn, lost, and repaired by the next record | continues at the same byte, nothing is lost | the same |
| Another process writes to the same pipe | no mixed line; 317,751 of 471,300 lost | no mixed line; 1,136 of 561,961 lost | no mixed line, 0 lost |

The ranges for SIGKILL and SIGQUIT include runs of an earlier build with the same ring. "Partial write" is tested with the full disk and with the full pipe.

More on some rows:

- **How late may a record appear?** On an idle server, 0.1 ms after the answer (median; 0.3 ms at most in 200 tries). When a record follows another one within the same tick, 9 ms (median; 9.5 ms at most). Master: 0.01 ms. **VERIFIED** (`visible`)
- **When is a record dropped?** (a) The ring is full and `overflow` is `drop`. (b) The record is larger than half of the ring. (c) The record cannot be built (no memory, or a JS template throws). (d) At the exit or when the log is removed, if the destination takes nothing for one second. (e) After a rotation, if the old file ends inside a record and its rest cannot be written. (b), (c) without memory, and (e) are from reading, not from a run.
- **How is the loss counted?** (a) to (c) and (e) add one to `lost` in `/status`. (a) to (c) also give a marker line where the records are missing. (d) is an alert in the error log with the number. SIGKILL and a crash are not counted: nobody is left to count.
- **Rotation.** The main engine gives the new descriptor to the writer thread and does not wait. On master it waits for the mutex (`src/nxt_router_access_log.c:1091`), so a stopped disk stops the main engine, and with it `/status` and the configuration. Records that are in memory go to the new file.
- **`wait` does not block the engine.** Only the request that found no space waits, before its connection takes the next request. The response is already sent. The engine serves its other connections, `/status` works, and the writer thread wakes the request. This keeps the rule "an engine thread must never block". `wait` does not mean "logged before answered": neither does master.
- **Two objects for one file.** A change of `buffer` or `overflow` makes a second log object for the same path for a moment. Each `write()` ends at the end of a line, so whole records interleave, never parts. An earlier version of the prototype cut a large write at 256 KiB and broke 2 to 3 records in 1 million; the `reconf` test found it.

### 6.3 Flush once per loop iteration, or a writer thread

Same ring and same plan, three ways to write. "Loop": each engine writes its ring at the end of an event loop iteration, under the mutex. "Timer": each engine writes every 10 ms, as nginx does with `buffer` and `flush`. "Thread": the prototype.

| Threads | Format | Way | Runs | Requests/s | Router CPU, ns/request | above "off" | `write()` of the log for 1,000 records | p99.9, us |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | - | no log | 8 | 152,754 (127,842 to 158,977) | 6,443 (6,224 to 7,692) | - | - | 2,970 (1,550 to 5,070) |
| 1 | text | master | 4 | 133,171 (105,193 to 141,167) | 7,380 (7,020 to 9,420) | 938 | 1000.0 | 2,105 (1,900 to 5,110) |
| 1 | text | loop | 4 | 138,674 (135,714 to 144,696) | 7,072 (6,847 to 7,225) | 630 | 31.3 | 2,655 (1,800 to 3,740) |
| 1 | text | timer | 4 | 147,526 (140,840 to 149,303) | 6,658 (6,594 to 6,993) | 214 | 1.7 | 2,835 (1,710 to 3,900) |
| 1 | text | thread | 4 | 145,334 (108,476 to 150,933) | 6,745 (6,499 to 9,002) | 302 | 1.7 | 3,250 (1,840 to 3,630) |
| 1 | json | PR 196 | 4 | 110,174 (106,754 to 112,965) | 8,933 (8,733 to 9,284) | 2,490 | 1000.0 | 2,900 (1,820 to 3,300) |
| 1 | json | loop | 4 | 118,824 (112,096 to 137,735) | 8,280 (7,185 to 8,847) | 1,838 | 31.3 | 3,040 (2,650 to 3,940) |
| 1 | json | timer | 4 | 141,234 (139,609 to 142,488) | 6,964 (6,897 to 7,033) | 521 | 4.9 | 2,520 (2,420 to 3,020) |
| 1 | json | thread | 4 | 133,500 (118,684 to 146,757) | 7,453 (6,693 to 8,311) | 1,010 | 4.8 | 2,300 (1,690 to 3,950) |
| 4 | - | no log | 8 | 327,110 (304,804 to 340,149) | 6,340 (5,724 to 6,459) | - | - | 7,735 (5,490 to 8,390) |
| 4 | text | master | 4 | 247,238 (239,487 to 272,420) | 8,614 (8,068 to 8,747) | 2,275 | 1000.0 | 4,100 (3,770 to 6,350) |
| 4 | text | loop | 4 | 286,206 (257,164 to 310,693) | 7,178 (6,708 to 8,088) | 838 | 155.9 | 6,495 (5,340 to 6,960) |
| 4 | text | timer | 4 | 312,180 (300,767 to 328,931) | 6,684 (6,155 to 6,917) | 344 | 1.9 | 6,795 (5,470 to 8,310) |
| 4 | text | thread | 4 | 312,372 (278,468 to 323,374) | 6,798 (6,348 to 7,239) | 458 | 1.9 | 7,615 (4,820 to 8,620) |
| 4 | json | PR 196 | 4 | 152,578 (146,389 to 159,368) | 13,750 (13,231 to 14,107) | 7,410 | 1000.0 | 6,700 (5,780 to 8,060) |
| 4 | json | loop | 4 | 292,041 (281,686 to 302,839) | 7,498 (7,108 to 7,632) | 1,159 | 136.0 | 4,965 (4,780 to 5,100) |
| 4 | json | timer | 4 | 294,212 (262,158 to 322,497) | 7,009 (6,898 to 7,507) | 670 | 4.9 | 7,805 (5,300 to 8,060) |
| 4 | json | thread | 4 | 310,850 (287,163 to 321,862) | 6,751 (6,659 to 7,520) | 412 | 4.9 | 6,115 (4,210 to 6,840) |

- **Loop** saves less than expected. With 4 threads an iteration has only 6 to 7 records, so there are 136 to 156 `write()` for 1,000 records, and the engines still meet at the mutex. It costs 1.7 to 3.5 times as much as the other two.
- **Timer and thread cost the same.** The difference is inside the noise. So the thread is not chosen for its CPU cost.
- **The thread is chosen for its failures.** With loop and timer an engine calls `write()`. A stopped disk stops it, as on master. With the thread no engine waits for a disk or a pipe, and only one thread writes a file, so there is no torn line between engines.
- At part load (22,000 requests/s, 1 thread, 3 runs) the order is the same: above "off", master 1,500 ns, loop 670, timer 450, thread 520. At 2,400 requests/s: 1,660, 910, 1,210, 1,410, with a range as large as the differences.

Runs: `out/flush.jsonl`, `out/flush-part.jsonl`. **VERIFIED**

### 6.4 One thread or a pool?

One thread is enough. It used 3 percent of one CPU at about 75 MB/s of text and 7 percent at about 190 MB/s of JSON (310,000 requests/s). **VERIFIED** (`threads_pct` in `out/flush.jsonl`). At this rate one thread could write more than 2 GB/s to the page cache. **GUESS**, a straight line.

A pool would solve another problem: one slow destination holds the thread, and the other logs wait. Today a configuration has one access log, so the case does not exist. When several sinks come, use one thread for each sink, not a pool: the order of the records stays, and no lock is needed. Envoy does this: one flush thread for each file (`access_log_manager_impl.cc`, `flushThreadFunc()`).

### 6.5 What the prototype changes for tests and users

- The project's tests `test_access_log.py`, `test_status.py`, `test_usr1.py`, `test_return.py`, `test_static_fallback.py`, `test_variables.py` and `test_config_validation_errors.py`: master fails 3 (no IPv6 in the container). The prototype fails the same 3 and 2 more: `test_access_log_counts_a_failed_write` and `test_access_log_rate_limits_the_warning`. Both write to `/dev/full` and expect `lost: 1` at once. In the new contract the record is not lost yet, it stays in memory. This is an intended change of a documented contract, so it needs a decision. **VERIFIED**
- `./build/tests` passes. It drives the sync path only. **VERIFIED**
- The records are the same bytes as on master (7 text formats, 3 object formats) and on PR 196 (`"json"`), for 7 requests with hostile bytes, in all modes (`scripts/same.py`). The escaper gives the same bytes as master for 300,000 random strings and for the 26 frozen vectors of exp#70 that apply (`scripts/esctest.sh`). **VERIFIED**
- The ring passed a stress test with 9.6 million records, short writes and stalls (`scripts/ringtest.sh`). AddressSanitizer reports nothing under load with 40 configuration changes and 160 rotations. ThreadSanitizer reports no race in the ring or in the writer. These two runs are from the build before the last change, which detaches the thread. **VERIFIED**

## 7. The switch for a route

- `"access_log": false` in an action. The test is in `nxt_http_request_close_handler()`, before the `if` condition and before any work on the record.
- The nearest value wins. A route that passes to other routes gives its value to them, and an inner action or a `fallback` can set it again. Checked by `scripts/route.py`. **VERIFIED**
- A request that no route takes (404), and a request that is refused before the routes (400), is logged. **VERIFIED** for the 404.
- The change is 50 lines and is independent of everything else in this report. It can land first.
- Limit: a switched-off route also hides its errors. In the test a 500 of such a route is not logged. HAProxy and nginx do the same. A later value such as `"errors"` could keep records with status 500 and above. This is a decision, not a defect.
- `if` cannot replace it: `if` tests one string for empty, `0`, `false`, `null` or `undefined` (`src/nxt_http_request.c:1757-1762`), it is not an expression (exp#107), and it renders a template for each request.

## 8. How the open work fits together

### 8.1 Each pull request

| PR | What stays | What must change | Conflict |
| --- | --- | --- | --- |
| 196, `"json"` | the names, the types, the tests, the docs | the C code becomes a table of about 60 lines on the plan. The prototype has this table and writes the same bytes | with 778, see below |
| 778, redaction | the option `log_credentials`, the tests | nothing in the idea: a literal at configuration time costs nothing per request | with 196 in `src/nxt_router_access_log.c`, and with master in `build-test.yml`. **VERIFIED** (`git merge-tree`) |
| 792, bound | the option, the ceiling | check the bound before the copy, not after. In the ring the check costs one comparison. The bound must be at most half of `buffer` | none. 196 + 792 merges, builds, and the bound also covers `"json"`. **VERIFIED** |
| 954, sink | the table, the version, the file sink | the contract of `write()`, see 8.2 | none in text with 196, 778 or 792 |
| 284, 791 | closed: each value is escaped, a loss is counted | the torn line, its repair and the retry limit are needed only for sync mode | - |

**Name conflict.** PR 196 and PR 778 both add a static function `nxt_router_access_log_redact(nxt_mp_t *, nxt_str_t *)` with the same signature and a different job. 196 replaces the values of signature keys in a query, for each request. 778 replaces a variable in a format, once. After a merge by hand the compiler stops at the second definition. Worse: if someone keeps only one of them, both call sites still compile. Rename them, for example `nxt_router_access_log_redact_query()` and `nxt_router_access_log_redact_format()`. **VERIFIED**

**Two meanings of "credential".** 778 covers four headers. 196 covers seven query keys. `log_credentials: true` should say if it also turns off the redaction of the query. Neither PR says so.

### 8.2 The sink interface must change before it is merged

PR 954 says: "Write one complete record", "a short count is a lost record", "The sink must not block indefinitely" (`src/nxt_log_sink.h`, lines 52 to 67 at `8eeba3c0`). Each of these three stops batching:

- one record for each call means one system call for each request;
- "short count = lost record" is wrong for a batch: a pipe takes a part of a batch in normal work;
- a sink that may not wait cannot be used from a writer thread in the simple way, and an engine thread must not call one that does.

`write` gets a new contract and one more argument. `limit`, `wait`, `reopen` and `sync` are new, and `flush` goes. Nothing has shipped, so the version stays 1:

```c
struct nxt_log_sink_s {
    uint32_t     version;
    const char   *name;

    void         *(*open)(nxt_mp_t *mp, const nxt_conf_value_t *conf);
    void         (*close)(void *sink);

    /*
     * One or more whole records; each ends with "\n", and no value has a raw
     * "\n", so a sink that sends one record for each message can split here.
     * Returns the number of bytes taken, from the start.  Fewer than "length"
     * is not a loss: the caller keeps the rest and continues at that byte.
     * 0 with NXT_EAGAIN: full, call wait().  0 with another errno: failed,
     * the caller calls again later.  A record that the destination can never
     * take (EMSGSIZE) is stepped over and added to "*refused".
     *
     * Only the writer thread calls it, or an engine that holds the mutex of
     * the log in sync mode.  So it needs no lock.  It may wait for the disk.
     * It must not call the log.
     */
    ssize_t      (*write)(void *sink, const u_char *start, size_t length,
                          nxt_uint_t *refused);

    /* The most bytes for one call; 0 is no limit.  PIPE_BUF for a pipe. */
    size_t       (*limit)(void *sink);

    /* Wait until write() can take more, or for "timeout" ms. */
    void         (*wait)(void *sink, nxt_msec_t timeout);

    /* Between two records.  Takes the descriptor.  Replaces dup2(). */
    int          (*reopen)(void *sink, nxt_fd_t fd);

    /* fdatasync() for a later "sync" option.  NULL: not possible. */
    int          (*sync)(void *sink);
};
```

The prototype has these operations inside the writer thread, for the file and the pipe. It has no table yet, so this interface was not compiled.

A text format may hold a literal newline of the operator. A sink that sends one record for each message must refuse such a format when the configuration is checked.

Why no `flush`: the ring is the buffer, so a sink needs none of its own. In PR 954 nothing calls it. **VERIFIED**

A wrong statement to correct in `docs/log-sink-interface.md` of PR 954: "the error log already has a syslog path for `ALERT`". That code is inside `#if 0` (`src/nxt_log.c` and `src/nxt_app_log.c`). **VERIFIED**

### 8.3 The loss counter, rotation, and the error log

- **Counter.** It stays in the log object, as #541 and #791 decided. The sink reports only bytes and `refused`. Add to `/status`: `buffered` (records in memory now) and `write_errors`. Without `buffered`, a full disk shows `lost: 0` until the ring is full.
- **Rotation.** `SIGUSR1` stays. The new descriptor goes to the writer thread, through `reopen`.
- **Error log.** It must not use the ring or the writer thread. Each process writes it, a crash must not lose the last lines, and it is the place where the log reports its own errors. It shares two things with the access log: the names (exp#214) and the escape function. So move `nxt_access_log_json_escape()` to libnxt as `nxt_json_escape()` in the first step.
- A JSON error log has one trap: a message is cut at 2,048 bytes (`src/nxt_log.h:19`). A cut JSON line is not JSON. Reserve the last bytes for `..."}` and escape before the cut.

### 8.4 Order of landing

Sizes: S is up to about 150 lines, M up to about 600, L is more.

| Step | What | Size | Needs | Useful alone |
| --- | --- | --- | --- | --- |
| 1 | the route switch | S | - | yes: health checks and static files cost nothing |
| 2 | defects 1 to 3 of section 10 | S | - | yes, also for 1.37.x |
| 3 | PR 196, with the names of exp#214, and a renamed `redact` | exists | - | yes. Its tests then protect the next steps |
| 4 | PR 778, renamed function | exists | 3 | yes |
| 5 | the plan: text, object, `"json"`; the escape in libnxt | M | 3, 4 | yes: less CPU in each mode, the same bytes, still one `write()` for each request |
| 6 | PR 954 with the contract of 8.2 | S | 5 | no |
| 7 | the ring and the writer thread; async is the default; `overflow`; `/status` | L | 6 | yes: this is the large step |
| 8 | PR 792: bound and field limit, checked before the copy | S | 7 | yes |
| 9 | a descriptor sink for stdout, then syslog | M | 6, 7 | yes, for containers and systemd |
| 10 | JSON error log | M | 5 | yes |
| 11 | trace ID, application name, server port | S | 5 | yes: one table row for each |

Steps 1 and 2 can go to a patch release. Step 7 changes a documented contract, so it belongs to 1.38.

Steps 3 and 5 touch the same code. PR 196 first is still better: its names are the public part, and its 227 lines of tests are the check that the plan writes the same bytes.

## 9. Gaps that the material does not raise

1. **The loss marker is not JSON.** `#freeunit: lost N record(s)` stands in a file of JSON lines. A strict reader stops at it or drops it. It happens on master today with an object format. **VERIFIED** (`scripts/defects.py`, `marker-in-json`). The writer contract names a JSON field as an alternative (D3), but not this effect. The prototype writes a JSON marker for `"json"`: `{"timestamp":...,"severity_text":"warn","severity_number":13,"body":"access log records lost","unit.access_log.lost":N}`.
2. **stdout under systemd.** `"path": "/dev/stdout"` works when stdout is a pipe. When it is a socket, as with the journal, `open()` fails with ENXIO and the configuration is refused with status 500. **VERIFIED**. A path cannot solve this. A sink that takes descriptor 1 from main can. exp#77 wants a stdout sink; the material does not mention the socket case.
3. **A pipe with other writers.** Batches make this new. In a container the error log and the applications can write to the same pipe. Only a write of at most `PIPE_BUF` (4,096) bytes is not mixed with other writers. The prototype cuts a batch at line ends below that size, and the `shared-pipe` test finds no mixed line. **VERIFIED**. The material speaks of batches and of pipes, but not of both.
4. **Silent loss through `if`.** When the `if` condition cannot be rendered, the request gets no record, no count and no warning (`src/nxt_http_request.c:1284`). For an audit log this is a loss. Count it.
5. **Order.** With a ring for each engine, records of different engines are out of order by up to one tick. No reader may depend on the order of lines. Document it. Master does not promise an order either, but in practice it is almost sorted.
6. **The meaning of `timestamp`.** It is the end of the request. OpenTelemetry traces use the start. A reader who joins both needs one sentence in the docs: start = `timestamp` - `unit.request.duration`. A long request or a WebSocket has no record until it ends, and none if the router dies.
7. **No room for the next names.** PR 196 fills an array of 16 attributes on the stack with 16 calls and does not check the limit (`NXT_ACCESS_LOG_ATTRS`). Its text says that `server.port`, `unit.application.*` and the trace fields "can be added". The first one writes beyond the array when all other values are present. **VERIFIED** by counting the calls at `dd880a10`; not run. The plan has no such array.
8. **Secrets in a query.** The seven keys of PR 196 are signature keys. `access_token`, `token`, `code`, `password` and `api_key` are written as they are. The referer has the query of the page before, not redacted. The text and object formats redact no query at all.
9. **Personal data.** Nobody asks for a client address without its last part. Caddy has filters for this. With the plan it is one more value kind and costs nothing when it is not used.
10. **Memory.** 1 MiB for each router thread. An empty ring starts at its beginning, so a server with little traffic touches only a small part. At full load all of it is used: the router grew from 4.3 to 8.4 MB with 4 threads (`out/rss.jsonl`). **VERIFIED**. With 64 threads it is 64 MiB. During a change of the settings two logs exist.
11. **The name `buffer: 0` and the lost counter.** The counter belongs to the log object. A change of path, `buffer` or `overflow` starts it at zero. A monitor must accept a counter that restarts.
12. **When is a rotation finished?** `SIGUSR1` returns at once. A script that compresses the old file directly after it can lose lines, on master too. `delaycompress` hides this. An answer from the control API would solve it.
13. **A crash of the router.** Up to one tick of records is lost at SIGKILL or a crash. If the rings were in a memfd that main also holds, main could write the rest after the router died. The positions are already in the ring. An idea for later. **GUESS** that it is worth it.

## 10. Defects

All of these are on master, unless marked. Runs: `scripts/defects.py`, output in `out/defects.jsonl`.

1. **A response header freezes the values of the log.** `$body_bytes_sent`, `$status`, `$request_time` and `$time_local` are cached for the request (`src/nxt_http_variables.c:61-127`), and the log reads the same cache (`src/nxt_router_access_log.c:690`). Scenario: a route has `"response_headers": {"X-Info": "$body_bytes_sent ..."}` and the log format has `$body_bytes_sent`. The header is made before the body, so the log writes `0` for a file of 5,000 bytes. `$request_time` is the time until the header, not the whole time. An `if` that uses such a variable is evaluated at the end and is safe. **VERIFIED**: `0 200 0.000` with the header, `5000 200 0.000` without. The prototype reads these values fresh.
2. **A torn line survives a restart.** `torn` is only in memory. Scenario: the disk is full and a record is cut; the server is restarted; the disk has space again. The first record is glued to the cut one, both are unreadable, and `lost` is 0. **VERIFIED**. The prototype has the same defect: it does not open the file. Repair: main reads the last byte of a regular file when it opens it and writes a newline if it is missing.
3. **An engine thread writes the time cache of the main thread.** `nxt_log_moderate_allow()` sets `mod->timer.task = &nxt_main_task` (`src/nxt_log_moderation.c:64`), but adds the timer to the engine of the current thread. The handler then calls `nxt_thread_time(task->thread)` for the main thread. Scenario: records are lost on a router thread, one second later the timer runs there, and at the same moment the main thread uses its cached time. ThreadSanitizer shows the race on `realtime` and `update`. The effect can be a wrong second in a line of the error log. **VERIFIED** for the race, **GUESS** for the effect.
4. **A comment and a contract are wrong.** `src/nxt_router_access_log.c:467` and the comment at the mutex in `src/nxt_router.h:541-548` say that the descriptor is blocking. Main opens it with `O_NONBLOCK` (`src/nxt_file.c:18-19`). For a file this has no effect. For a pipe a full pipe gives EAGAIN and the record is lost at once: with a reader that comes 2 seconds late, master lost 2,696 of 3,000 records. **VERIFIED**
5. **A short wait does not wait** (not reached today). `nxt_thread_cond_wait()` and `nxt_sem_wait()` add the timeout to a cached real time that is updated once a second (`src/nxt_thread_cond.c:87-91`, `src/nxt_semaphore.c:132-135`). A timeout below one second can already be over, and a loop around it burns CPU. The only caller is the thread pool. Whoever writes a writer thread will meet it. **VERIFIED** by reading; the prototype has its own wait for this reason.
6. **PR 196:** the array without a limit, see gap 7.

One more was in the prototype and is repaired: two uses of `$request_id` in one record gave two values. The project's own test found it.

## 11. Decisions for the maintainer

1. **Contract of `lost`.** In async mode a failed write is not a loss, only a full buffer is. Two tests and the text of 1.37.1 say otherwise. I recommend the new contract, with `buffered` and `write_errors` in `/status`.
2. **Names.** `buffer` and `overflow`, or others. I recommend one number instead of an extra option `"mode": "sync"`.
3. **Default size.** 256 KiB for each engine lost 20 of 560,000 records in one run on a full machine, with a healthy disk: the writer thread got no CPU for some milliseconds. I recommend 1 MiB.
4. **Tick.** 10 ms is a constant in the prototype. A larger one saves little (section 6.3) and loses more at a SIGKILL. I recommend no option.
5. **Marker in JSON logs.** A JSON line for `"json"`. For the object format too? That changes the output of 1.37.1. I recommend yes, in 1.38.
6. **`wait` and the exit.** With a reader that is gone, the exit waits one second and then gives up, with an alert. An audit log may want longer. I recommend a constant first.
7. **Does `access_log: false` also hide errors?** I recommend yes, and `"errors"` later if someone asks.
8. **`log_credentials` and the query.** One option for both, or two.
9. **The order of steps 3 and 5** in section 8.4.

## 12. Not established

- More than 4 CPUs, a second socket, arm64, musl, FreeBSD, macOS. The ring uses the atomic operations of the tree. On arm64 the full barrier costs more. Not measured.
- Hardware counters: the machine has none. So there are no instructions for each request, only time.
- TLS, proxy, large bodies. There the log is a smaller part of a request.
- A real slow disk. The test stops the file system (`fsfreeze`), which is the extreme case. NFS was not tried.
- Docker and Kubernetes end to end. Only the pipe itself was tested, with a reader of ours.
- JS formats: njs is not in the image. The code path exists and compiles without njs only. **Not run.**
- The Promela model does not cover the ring, the wakeup and the `wait` path. The stress test and ThreadSanitizer are not a proof. The three places that need one: `idle`, `waiters`, and the restart of an empty ring.
- `listen_threads` was changed under load with 2 to 5 threads. A ring of a removed thread is given to the next new thread. A leak check over many changes was not made.
- The whole pytest suite was not run, only the seven files named in 6.5.
- The C tests cover the sync path. The ring has only the external stress test.

## 13. How to repeat

All paths are below `WORK/alog-a/`.

| Command | Result |
| --- | --- |
| `git archive 6c39190c \| tar -x -C t/proto && git apply prototype.patch` in `t/proto` | the source of the prototype |
| `PY=1 scripts/build.sh proto proto` | `bin/proto/unitd` and the Python module, in a container |
| `scripts/final2.sh text:0 ... text:4` | the mode table: `out/modes-text.jsonl`; `python3 scripts/sum.py out/modes-text.jsonl` |
| `scripts/final2.sh json:0 ... json:3` | object and `"json"`: `out/modes-json.jsonl` |
| `scripts/final2.sh variants:0 ...` | section 4: `out/variants.jsonl`; `python3 scripts/sum2.py variants`, `python3 scripts/sum2.py prof` |
| `scripts/final2.sh flush:0 ... part` | section 6.3: `out/flush.jsonl`; `python3 scripts/sum2.py flush` |
| `scripts/behave.sh FILE late:3000 master async-drop async-wait` | one behaviour test; others: `never`, `full`, `frozen`, `rotate`, `reconf`, `kill`, `quit`, `visible`, `shared` |
| `scripts/pytest.sh proto test/test_access_log.py` | the project's tests |
| `scripts/ringtest.sh`, `scripts/esctest.sh` | the ring, the escape |

`scripts/instr.py`, `alloccount.py` and `loopvariant.py` make the special builds of sections 4, 5 and 6.3 from a copy of a tree. The image is made by `img/Dockerfile`: `fu-php83-py` with `strace` and `perf`.

Notes:

- The image was built with `docker build --network host`, because `apt-get` needs the network. All runs are without it.
- The `frozen` test uses a privileged container and a loop device.
- `out/old/` has two disturbed series. They are not used.
- Ports, file names and the tick are fixed in the scripts.
