# HTTP/1 over TLS: what makes it slower?

- built: all 68193ffaaf218aed79c123c782f4297e59078607; "http2" is off in every listener
- machine: aarch64, kernel 7.3.10-0-virt
- CPUs: server {0}, load {1}
- rounds: 4 of 4, 5 s, 16 connections
- hardware counters: none

Router CPU per request. "busy" is how much of its CPU the router
used; far below 100% means that the load was the limit, not the
server.

| protocol | response | build | CPU us | instructions | cycles | requests/s | busy % | page faults |
|---|---|---|---|---|---|---|---|---|
| tls-h1 | empty | plain | 12.04 | - | - | 80632 | 97 | 0.118 |
| tls-h1 | empty | plain2 | 12.18 | - | - | 78416 | 97 | 0.117 |
| tls-h1 | empty | plain-library | 13.79 | - | - | 71285 | 98 | 0.321 |
| tls-h1 | empty | h2-stubs | 12.53 | - | - | 75058 | 96 | 0.118 |
| tls-h1 | empty | h2-module | 12.34 | - | - | 79690 | 98 | 0.117 |
| tls-h1 | empty | h2 | 14.06 | - | - | 70094 | 99 | 0.323 |
| tls-h1 | small | plain | 24.91 | - | - | 39619 | 99 | 0.459 |
| tls-h1 | small | plain2 | 24.97 | - | - | 39572 | 99 | 0.459 |
| tls-h1 | small | plain-library | 26.24 | - | - | 37587 | 99 | 0.576 |
| tls-h1 | small | h2-stubs | 25.03 | - | - | 39500 | 99 | 0.458 |
| tls-h1 | small | h2-module | 25.58 | - | - | 38685 | 99 | 0.461 |
| tls-h1 | small | h2 | 26.64 | - | - | 37125 | 99 | 0.576 |

Differences inside the rounds: median (lowest..highest).  A name with
a "2" is the same program as the name without it: that is the noise.
The README says what the other builds are.

| protocol | response | build | against | value | difference |
|---|---|---|---|---|---|
| tls-h1 | empty | plain2 | tls-h1 plain | us | -0.8% (-5.2..+5.5) |
| tls-h1 | empty | plain-library | tls-h1 plain | us | +15.3% (+7.9..+16.0) |
| tls-h1 | empty | h2-stubs | tls-h1 plain | us | +2.1% (-1.1..+6.1) |
| tls-h1 | empty | h2-module | tls-h1 plain | us | +2.4% (-5.5..+11.8) |
| tls-h1 | empty | h2 | tls-h1 plain | us | +16.4% (+11.1..+18.5) |
| tls-h1 | small | plain2 | tls-h1 plain | us | +0.6% (-1.3..+1.8) |
| tls-h1 | small | plain-library | tls-h1 plain | us | +5.8% (+5.2..+6.3) |
| tls-h1 | small | h2-stubs | tls-h1 plain | us | +0.5% (-0.9..+2.2) |
| tls-h1 | small | h2-module | tls-h1 plain | us | +2.4% (+1.0..+5.9) |
| tls-h1 | small | h2 | tls-h1 plain | us | +7.2% (+5.0..+8.0) |
