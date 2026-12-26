# Both access log prototypes, measured by one script

2026-12-26, master 6c39190c, 4 CPUs (Xeon 2.1 GHz) that the load client shares, one container,
nothing else running. 5 rounds of 3 seconds, the order of the modes rotates. Load: `return 200`,
3 client threads with 40 connections each. Median (minimum to maximum).

A has a buffer of 1 MiB for each router thread by default, B one of 256 KiB.

| Load | Mode | Requests/s | Router CPU, ns/request |
|---|---|---|---|
| text, 1 thread | no log | 157,294 (156,237 to 160,515) | 6,190 |
| | master | 139,699 (135,213 to 144,156) | 7,062 |
| | A, drop | 156,238 (147,389 to 161,126) | 6,379 |
| | B, drop | 151,616 (149,718 to 153,035) | 6,668 |
| | A, sync | 145,907 (139,771 to 148,001) | 6,771 |
| | B, sync | 139,932 (137,313 to 142,252) | 7,029 |
| text, 4 threads | no log | 349,663 (330,747 to 366,172) | 5,744 |
| | master | 295,084 (274,762 to 310,484) | 7,567 |
| | A, drop | 353,362 (347,842 to 361,472) | 5,850 |
| | B, drop | 341,080 (337,966 to 364,069) | 6,152 |
| | A, wait | 341,051 (319,283 to 366,188) | 6,040 |
| | B, wait | 339,301 (335,874 to 346,782) | 6,430 |
| object format, 4 threads | master | 239,955 (231,568 to 253,536) | 9,182 |
| | A, drop | 344,041 (299,647 to 355,099) | 5,965 |
| | B, drop | 330,879 (304,488 to 347,723) | 6,659 |

In all 75 cells with a log: lines in the file + lost = requests, and lost was 0.

A uses less CPU than B in each mode, by 4 to 10 %. For requests/s the ranges of A and B overlap.

## Failures

| | master | A, drop | B, drop | A, wait | B, wait |
|---|---|---|---|---|---|
| FIFO, reader 2 s late, 20,000 requests: records delivered | 927 | 20,000 | 3,635 | 20,000 | 20,000 |
| same: time to answer all requests | 1.4 s | 1.4 s | 1.4 s | 2.4 s | 3.4 s |
| SIGTERM after the load, records missing, 3 runs | 0 | 0 | 0 | 0 | 0 |
| SIGKILL under load, records missing, 3 runs, a lower bound | 0, 0, 67 | 201, 751, 571 | 260, 80, 469 | 17, 1343, 28 | 0, 52, 261 |

A and B differ in the FIFO test because of the size of the buffer. The records that B did not
deliver were counted.

## Tests of the project

Builds with 0 warnings, C tests pass for both. `test_access_log.py` and `test_status.py`: both
fail `test_access_log_counts_a_failed_write` and `test_access_log_rate_limits_the_warning`
(`/dev/full`; `test_access_log_ipv6` fails on master too, no IPv6 here). A keeps the records and
tries again, so `lost` is 0, and the alert at the exit gives 2 more errors. B counts the record
as lost, as master does; its `/status` has a new member `written`, and the test compares the
whole object.

## Not measured

More than 4 CPUs, ARM, musl, a real slow disk, the Python application, p99.
