#!/bin/bash
# The runs of the report; each line with $H is one lock period of less than two minutes.
D=$(cd "$(dirname "$0")" && pwd); cd "$D/.."; H=scripts/hold.sh; b='python3 -I /s/behave.py'; m='python3 -I /s/modes.py'; c='python3 -I /s/bench.py 2.5'
rot() { local r=$1; shift; local M=("$@") K=$#; for i in $(seq 0 $((K-1))); do echo -n "${M[$(( (i + r * 3) % K ))]} "; done; }
cells() { for x in $2; do echo -n "$x:$1 "; done; }
text() { o=$(rot $1 off master-off route-off sync async-drop async-wait master master-b); $H modes-text.jsonl "$m ret1 2.5 $o" "$m ret4 2.5 $o" "$m ret8 2.5 $o" "$m app4 2.5 $o"; }
json() { o=$(rot $1 off sync async-drop async-wait master master-b); p=$(rot $1 off sync async-drop async-wait pr196 pr196-b)
  $H modes-json.jsonl "FMT=object $m ret1 2.5 $o" "FMT=object $m ret4 2.5 $o" "FMT=json $m ret1 2.5 $p" "FMT=json $m ret4 2.5 $p"; }
variants() { L=(); for th in 1 4; do L+=("$c $(rot $1 off:master:$th:off:null:real t1:master-st1:$th:text:ext4:real t2:master-st2:$th:text:ext4:real t3:master:$th:text:null:real t4:master:$th:text:shm:real t5:master:$th:text:ext4:real o1:master-st1:$th:object:ext4:real o2:master-st2:$th:object:ext4:real o5:master:$th:object:ext4:real j1:pr196-st1:$th:json:ext4:real j2:pr196-st2:$th:json:ext4:real j5:pr196:$th:json:ext4:real)"); done
  $H variants.jsonl "${L[@]}" "python3 -I /s/prof.py 2.5 text1:master-prof:1:text:ext4:real obj1:master-prof:1:object:ext4:real json1:pr196-prof:1:json:ext4:real text4:master-prof:4:text:ext4:real obj4:master-prof:4:object:ext4:real json4:pr196-prof:4:json:ext4:real"; }
flush() { L=(); for f in text json; do ref=master; [ $f = json ] && ref=pr196; for th in 1 4; do L+=("$c $(rot $1 off:proto:$th:off:null:real thread:proto:$th:$f:ext4:real loop:proto-loop:$th:$f:ext4:real timer:proto-timer:$th:$f:ext4:real ref:$ref:$th:$f:ext4:real)"); done; done; $H flush.jsonl "${L[@]}"; }
part() { L=(); for u in 5000 50000; do L+=("$c off:proto:1:off:null:real::$u thread:proto:1:text:ext4:real::$u loop:proto-loop:1:text:ext4:real::$u timer:proto-timer:1:text:ext4:real::$u ref:master:1:text:ext4:real::$u"); done; $H flush-part.jsonl "${L[@]}" "${L[@]}" "${L[@]}"; }
behave() { $H behave3.jsonl "$b quit master master async-drop async-drop async-wait" "$b visible:200 master async-drop" "$b shared master async-drop async-wait"; }
for x in "$@"; do ${x%:*} ${x#*:}; done
