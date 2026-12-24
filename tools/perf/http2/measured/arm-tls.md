# HTTP/1 over TLS: the split or the place of the code?

- built: before 93afde8f3c8c1d4a7081090af5fc6bdde0ff6f6a, after 68193ffaaf218aed79c123c782f4297e59078607, old 569dfa92675499a303d084fb0879c330e8bc3724 (after and old: --h2, NXT_H2P_MAX_REQUESTS raised)
- machine: aarch64, kernel 7.3.10-0-virt
- CPUs: server {0}, load {1}
- rounds: 8 of 8, 5 s, 16 connections
- hardware counters: none

Router CPU per request. "busy" is how much of its CPU the router
used; far below 100% means that the load was the limit, not the
server.

| protocol | response | build | CPU us | instructions | cycles | requests/s | busy % |
|---|---|---|---|---|---|---|---|
| tls-h1 | empty | before | 12.69 | - | - | 76260 | 97 |
| tls-h1 | empty | before2 | 12.90 | - | - | 75074 | 97 |
| tls-h1 | empty | before-turned | 12.68 | - | - | 76737 | 97 |
| tls-h1 | empty | after-without-h2 | 12.61 | - | - | 77261 | 97 |
| tls-h1 | empty | after-off | 13.67 | - | - | 72133 | 99 |
| tls-h1 | empty | after | 13.90 | - | - | 70884 | 99 |
| tls-h1 | empty | after-turned | 13.69 | - | - | 71999 | 99 |
| tls-h1 | small | before | 25.30 | - | - | 39058 | 99 |
| tls-h1 | small | before2 | 25.32 | - | - | 39010 | 99 |
| tls-h1 | small | before-turned | 25.45 | - | - | 38824 | 99 |
| tls-h1 | small | after-without-h2 | 24.83 | - | - | 39794 | 99 |
| tls-h1 | small | after-off | 26.51 | - | - | 37332 | 99 |
| tls-h1 | small | after | 26.49 | - | - | 37343 | 99 |
| tls-h1 | small | after-turned | 26.56 | - | - | 37214 | 99 |
| tls-h1 | big | after | 181.02 | - | - | 5484 | 99 |
| h2-16 | big | old | 259.34 | - | - | 3824 | 99 |
| h2-16 | big | after | 228.81 | - | - | 4338 | 99 |
| h2-1 | big | old | 298.92 | - | - | 3332 | 99 |
| h2-1 | big | after | 254.64 | - | - | 3910 | 99 |

Differences inside the rounds: median (lowest..highest).  "before2"
is the same program as "before", and a "turned" build is the same
code linked in the opposite order.

| protocol | response | build | against | value | difference |
|---|---|---|---|---|---|
| tls-h1 | empty | before2 | tls-h1 before | us | +0.6% (-7.3..+7.9) |
| tls-h1 | empty | before-turned | tls-h1 before | us | +1.0% (-10.1..+7.6) |
| tls-h1 | empty | after-without-h2 | tls-h1 before | us | -1.7% (-9.6..+9.5) |
| tls-h1 | empty | after-off | tls-h1 before | us | +9.8% (+3.6..+13.9) |
| tls-h1 | empty | after | tls-h1 before | us | +11.0% (+5.5..+17.9) |
| tls-h1 | empty | after-turned | tls-h1 before | us | +7.5% (+5.3..+17.9) |
| tls-h1 | small | before2 | tls-h1 before | us | +0.4% (-2.8..+1.8) |
| tls-h1 | small | before-turned | tls-h1 before | us | +1.1% (-1.9..+3.3) |
| tls-h1 | small | after-without-h2 | tls-h1 before | us | -1.8% (-4.0..+0.0) |
| tls-h1 | small | after-off | tls-h1 before | us | +5.2% (+1.8..+7.1) |
| tls-h1 | small | after | tls-h1 before | us | +5.1% (+3.7..+8.8) |
| tls-h1 | small | after-turned | tls-h1 before | us | +4.4% (+2.9..+7.0) |
| h2-16 | big | after | h2-16 old | us | -11.7% (-13.9..-10.3) |
| h2-16 | big | after | tls-h1 after | us | +25.8% (+24.4..+27.4) |
| h2-1 | big | after | h2-1 old | us | -14.1% (-19.0..-3.2) |
| h2-1 | big | after | tls-h1 after | us | +40.4% (+35.9..+45.0) |
