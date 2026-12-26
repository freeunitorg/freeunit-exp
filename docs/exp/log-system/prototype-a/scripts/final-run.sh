#!/bin/bash
# The runs of the report.  final.sh behave|text|json|variants|flush|prof
D=$(cd "$(dirname "$0")" && pwd); cd "$D/.."; H=scripts/hold.sh; b='python3 -I /s/behave.py'; m='python3 -I /s/modes.py'
rot() { local r=$1; shift; local M=("$@") K=$#; for i in $(seq 0 $((K-1))); do echo -n "${M[$(( (i + r * 3) % K ))]} "; done; }
for part in "$@"; do case $part in
behave) $H behave-final.jsonl "$b never:20000 master async-drop async-wait" "$b full:4000 master async-drop async-wait async-drop+65536" "$b rotate master async-drop async-wait" "$b reconf master two async-drop" "$b kill master master async-drop async-drop async-drop"
  $H behave-final.jsonl "$b quit master master async-drop async-drop async-wait" "$b visible:200 master async-drop" "$b shared master async-drop async-wait"
  scripts/behave.sh behave-final.jsonl frozen:8000 master sync async-drop async-wait;;
text) for r in 0 1 2 3 4; do o=$(rot $r off master-off route-off sync async-drop async-wait master master-b); $H modes-text.jsonl "$m ret1 3 $o" "$m ret4 3 $o"; $H modes-text.jsonl "$m app4 3 $o" "$m ret8 3 $o"; done;;
json) for r in 0 1 2 3 4; do o=$(rot $r off sync async-drop async-wait master master-b); p=$(rot $r off sync async-drop async-wait pr196 pr196-b)
  $H modes-object.jsonl "FMT=object $m ret1 3 $o" "FMT=object $m ret4 3 $o"; $H modes-json.jsonl "FMT=json $m ret1 3 $p" "FMT=json $m ret4 3 $p"; done;;
variants) for r in 0 1 2 3 4; do for th in 1 4; do c=$(rot $r off:master:$th:off:null:real t1:master-st1:$th:text:ext4:real t2:master-st2:$th:text:ext4:real t3:master:$th:text:null:real t4:master:$th:text:shm:real t5:master:$th:text:ext4:real o1:master-st1:$th:object:ext4:real o2:master-st2:$th:object:ext4:real o5:master:$th:object:ext4:real j1:pr196-st1:$th:json:ext4:real j2:pr196-st2:$th:json:ext4:real j5:pr196:$th:json:ext4:real)
  $H variants.jsonl "python3 -I /s/bench.py 3 $c"; done; done;;
flush) for r in 0 1 2 3 4; do for f in text json; do ref=master; [ $f = json ] && ref=pr196; for th in 1 4; do c=$(rot $r off:proto:$th:off:null:real thread:proto:$th:$f:ext4:real loop:proto-loop:$th:$f:ext4:real timer:proto-timer:$th:$f:ext4:real ref:$ref:$th:$f:ext4:real)
  C[$th]="python3 -I /s/bench.py 3 $c"; done; $H flush-$f.jsonl "${C[1]}" "${C[4]}"; done; done
  $H flush-part.jsonl "python3 -I /s/bench.py 4 thread:proto:1:text:ext4:real::5000 loop:proto-loop:1:text:ext4:real::5000 timer:proto-timer:1:text:ext4:real::5000 ref:master:1:text:ext4:real::5000 off:proto:1:off:null:real::5000 thread2:proto:1:text:ext4:real::50000 loop2:proto-loop:1:text:ext4:real::50000 timer2:proto-timer:1:text:ext4:real::50000 ref2:master:1:text:ext4:real::50000 off2:proto:1:off:null:real::50000";;
prof) for r in 0 1 2 3 4; do $H prof.jsonl "python3 -I /s/prof.py 3 text1:master-prof:1:text:ext4:real obj1:master-prof:1:object:ext4:real json1:pr196-prof:1:json:ext4:real text4:master-prof:4:text:ext4:real obj4:master-prof:4:object:ext4:real json4:pr196-prof:4:json:ext4:real"; done;;
esac; done
