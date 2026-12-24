# HTTP/1 before and after the split, and HTTP/2

- built: before 93afde8f3c8c1d4a7081090af5fc6bdde0ff6f6a, after 569dfa92675499a303d084fb0879c330e8bc3724 (--h2, NXT_H2P_MAX_REQUESTS raised)
- machine: aarch64, kernel 7.3.10-0-virt
- CPUs: server {0}, load {1}
- rounds: 8 of 8, 5 s, 16 connections
- hardware counters: none

Router CPU per request. "busy" is how much of its CPU the router
used; far below 100% means that the load was the limit, not the
server.

| protocol | response | build | CPU us | instructions | cycles | requests/s | busy % |
|---|---|---|---|---|---|---|---|
| h1 | empty | before | 6.40 | - | - | 153380 | 98 |
| h1 | empty | before2 | 6.40 | - | - | 153152 | 98 |
| h1 | empty | after | 6.42 | - | - | 152818 | 98 |
| h1 | small | before | 11.57 | - | - | 85206 | 99 |
| h1 | small | before2 | 11.55 | - | - | 85266 | 99 |
| h1 | small | after | 11.48 | - | - | 85751 | 99 |
| h1 | big | before | 78.37 | - | - | 12672 | 99 |
| h1 | big | before2 | 79.00 | - | - | 12566 | 99 |
| h1 | big | after | 78.24 | - | - | 12691 | 99 |
| tls-h1 | empty | before | 12.36 | - | - | 79234 | 98 |
| tls-h1 | empty | before2 | 12.40 | - | - | 79170 | 98 |
| tls-h1 | empty | after | 13.69 | - | - | 71967 | 99 |
| tls-h1 | small | before | 25.39 | - | - | 38938 | 99 |
| tls-h1 | small | before2 | 25.18 | - | - | 39257 | 99 |
| tls-h1 | small | after | 26.66 | - | - | 37062 | 99 |
| tls-h1 | big | before | 181.58 | - | - | 5468 | 99 |
| tls-h1 | big | before2 | 179.81 | - | - | 5525 | 99 |
| tls-h1 | big | after | 180.53 | - | - | 5497 | 99 |
| h2-16 | empty | after | 7.39 | - | - | 133477 | 98 |
| h2-16 | empty | after2 | 7.81 | - | - | 126197 | 99 |
| h2-16 | small | after | 15.69 | - | - | 62991 | 99 |
| h2-16 | small | after2 | 15.55 | - | - | 63547 | 99 |
| h2-16 | big | after | 260.23 | - | - | 3825 | 99 |
| h2-16 | big | after2 | 258.29 | - | - | 3854 | 99 |
| h2-1 | empty | after | 16.75 | - | - | 58907 | 99 |
| h2-1 | empty | after2 | 16.73 | - | - | 59040 | 99 |
| h2-1 | small | after | 32.97 | - | - | 30067 | 99 |
| h2-1 | small | after2 | 33.08 | - | - | 29938 | 99 |
| h2-1 | big | after | 301.31 | - | - | 3304 | 99 |
| h2-1 | big | after2 | 288.81 | - | - | 3440 | 99 |

HTTP/1, differences inside the rounds: median (lowest..highest).
The noise is "before2" against "before", the same program.

| protocol | response | value | noise | after against before |
|---|---|---|---|---|
| h1 | empty | us | +0.2% (-1.7..+1.3) | +0.4% (-0.8..+2.2) |
| h1 | small | us | +0.0% (-1.2..+1.6) | -0.7% (-2.5..+1.1) |
| h1 | big | us | +0.6% (-3.2..+2.1) | -0.3% (-4.3..+1.2) |
| tls-h1 | empty | us | +0.6% (-8.8..+6.7) | +10.5% (+6.6..+16.2) |
| tls-h1 | small | us | -0.1% (-4.4..+1.6) | +4.9% (+1.9..+7.8) |
| tls-h1 | big | us | -1.2% (-3.0..+3.5) | -0.5% (-1.9..+3.0) |

HTTP/2 against HTTP/1.1 over TLS, in the "after" build.  The noise is
"after2" against "after", the same program.

| protocol | response | value | noise | against tls-h1 |
|---|---|---|---|---|
| h2-16 | empty | us | +6.2% (+3.0..+8.8) | -46.3% (-48.2..-44.5) |
| h2-16 | small | us | -0.9% (-7.8..+0.7) | -41.2% (-42.8..-40.0) |
| h2-16 | big | us | -0.8% (-4.4..+0.8) | +44.8% (+40.2..+48.9) |
| h2-1 | empty | us | +0.1% (-4.5..+3.6) | +22.3% (+19.2..+24.9) |
| h2-1 | small | us | +0.2% (-1.5..+1.2) | +24.5% (+22.3..+25.5) |
| h2-1 | big | us | -2.7% (-9.4..+4.7) | +66.3% (+59.4..+75.9) |
