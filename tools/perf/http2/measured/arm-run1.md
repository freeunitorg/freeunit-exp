# HTTP/1 before and after the split, and HTTP/2

- machine: aarch64, kernel 7.3.10-0-virt
- CPUs: server {0}, load {1}
- rounds: 8 of 8, 5 s, 16 connections
- hardware counters: none

Router CPU per request. "busy" is how much of its CPU the router
used; far below 100% means that the load was the limit, not the
server.

| protocol | response | build | CPU us | instructions | cycles | requests/s | busy % |
|---|---|---|---|---|---|---|---|
| h1 | empty | before | 6.38 | - | - | 153741 | 98 |
| h1 | empty | before2 | 6.38 | - | - | 153308 | 98 |
| h1 | empty | after | 6.38 | - | - | 153377 | 98 |
| h1 | small | before | 11.59 | - | - | 85054 | 99 |
| h1 | small | before2 | 11.55 | - | - | 85196 | 99 |
| h1 | small | after | 11.50 | - | - | 85710 | 99 |
| h1 | big | before | 77.04 | - | - | 12899 | 99 |
| h1 | big | before2 | 77.06 | - | - | 12909 | 99 |
| h1 | big | after | 76.94 | - | - | 12923 | 99 |
| tls-h1 | empty | before | 12.34 | - | - | 79248 | 98 |
| tls-h1 | empty | before2 | 12.51 | - | - | 78165 | 98 |
| tls-h1 | empty | after | 13.65 | - | - | 72081 | 98 |
| tls-h1 | small | before | 25.24 | - | - | 39087 | 99 |
| tls-h1 | small | before2 | 25.45 | - | - | 38782 | 99 |
| tls-h1 | small | after | 26.45 | - | - | 37230 | 98 |
| tls-h1 | big | before | 178.07 | - | - | 5582 | 99 |
| tls-h1 | big | before2 | 178.36 | - | - | 5572 | 99 |
| tls-h1 | big | after | 178.76 | - | - | 5564 | 99 |
| h2-16 | empty | after | 7.28 | - | - | 135112 | 99 |
| h2-16 | small | after | 15.73 | - | - | 62768 | 99 |
| h2-16 | big | after | 258.97 | - | - | 3844 | 100 |
| h2-1 | empty | after | 16.65 | - | - | 59214 | 99 |
| h2-1 | small | after | 32.79 | - | - | 30039 | 99 |
| h2-1 | big | after | 289.50 | - | - | 3444 | 99 |

HTTP/1, differences inside the rounds: median (lowest..highest).
The noise is "before2" against "before", the same program.

| protocol | response | value | noise | after against before |
|---|---|---|---|---|
| h1 | empty | us | +0.1% (-0.9..+0.6) | -0.1% (-0.9..+1.6) |
| h1 | small | us | -0.2% (-2.3..+3.0) | -0.5% (-2.4..+0.3) |
| h1 | big | us | -1.4% (-5.1..+1.3) | -0.6% (-6.0..+1.4) |
| tls-h1 | empty | us | +1.9% (-1.0..+3.9) | +11.4% (+6.4..+15.4) |
| tls-h1 | small | us | +0.7% (-1.8..+3.2) | +5.1% (+2.2..+7.5) |
| tls-h1 | big | us | +0.0% (-1.5..+1.0) | +0.7% (-2.5..+1.6) |
