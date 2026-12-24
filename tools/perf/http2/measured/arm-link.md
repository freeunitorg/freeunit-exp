# HTTP/1 over TLS: what makes it slower?

- built: all 68193ffaaf218aed79c123c782f4297e59078607; "http2" is off in every listener
- machine: aarch64, kernel 7.3.10-0-virt
- CPUs: server {0}, load {1}
- rounds: 8 of 8, 5 s, 16 connections
- hardware counters: none

Router CPU per request. "busy" is how much of its CPU the router
used; far below 100% means that the load was the limit, not the
server.

| protocol | response | build | CPU us | instructions | cycles | requests/s | busy % |
|---|---|---|---|---|---|---|---|
| tls-h1 | empty | plain | 11.84 | - | - | 82889 | 98 |
| tls-h1 | empty | plain2 | 11.93 | - | - | 82040 | 98 |
| tls-h1 | empty | plain-library | 13.76 | - | - | 71530 | 99 |
| tls-h1 | empty | h2-stubs | 12.05 | - | - | 80675 | 97 |
| tls-h1 | empty | h2-module | 12.26 | - | - | 79071 | 97 |
| tls-h1 | empty | h2 | 13.76 | - | - | 71554 | 99 |
| tls-h1 | small | plain | 25.25 | - | - | 39128 | 99 |
| tls-h1 | small | plain2 | 24.89 | - | - | 39744 | 99 |
| tls-h1 | small | plain-library | 26.39 | - | - | 37462 | 99 |
| tls-h1 | small | h2-stubs | 25.11 | - | - | 39408 | 99 |
| tls-h1 | small | h2-module | 25.09 | - | - | 39360 | 99 |
| tls-h1 | small | h2 | 26.33 | - | - | 37355 | 99 |

Differences inside the rounds: median (lowest..highest).  A name with
a "2" is the same program as the name without it: that is the noise.
The README says what the other builds are.

| protocol | response | build | against | value | difference |
|---|---|---|---|---|---|
| tls-h1 | empty | plain2 | tls-h1 plain | us | +0.7% (-6.9..+13.4) |
| tls-h1 | empty | plain-library | tls-h1 plain | us | +16.2% (+7.3..+22.7) |
| tls-h1 | empty | h2-stubs | tls-h1 plain | us | +0.8% (-11.3..+6.9) |
| tls-h1 | empty | h2-module | tls-h1 plain | us | +1.4% (-7.2..+11.9) |
| tls-h1 | empty | h2 | tls-h1 plain | us | +15.6% (+8.8..+20.1) |
| tls-h1 | small | plain2 | tls-h1 plain | us | -1.6% (-2.6..+0.8) |
| tls-h1 | small | plain-library | tls-h1 plain | us | +5.0% (+3.6..+7.4) |
| tls-h1 | small | h2-stubs | tls-h1 plain | us | -0.4% (-3.6..+1.4) |
| tls-h1 | small | h2-module | tls-h1 plain | us | -0.2% (-2.3..+1.0) |
| tls-h1 | small | h2 | tls-h1 plain | us | +4.8% (+2.9..+6.2) |
