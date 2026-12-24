#!/bin/sh
# run-unit.sh start NAME PAIR MODE [ENV=VALUE ...]
#     PAIR  a tree in ub/, for example ngtcp2-ossl35 or fake-ossl35-asan
#     MODE  engine|thread|thread-local|off (off: no HTTP/3)
#     Ports: BASE (HTTP), BASE+1 (HTTPS), BASE+2 (UDP); BASE=15000 by default.
#     The other words go to the environment of unitd, e.g. NXT_H3LAB_CPU=2.
#     THREADS=N in the environment: listen_threads, 1 by default.
# run-unit.sh stats NAME      one more record in run/NAME/stats.json, printed
# run-unit.sh reconf NAME [N] applies the configuration again, with
#                             listen_threads N (default 1)
# run-unit.sh stop NAME       stops all processes; prints the last statistics
#
# Everything is in run/NAME: state, log, pid, control socket, share, stats.json.
set -eu

L=$(cd "$(dirname "$0")" && pwd)
usage() { sed -n 2,15p "$0"; exit 2; }
[ $# -ge 2 ] || usage
verb=$1 name=$2; shift 2
R=$L/run/$name

api() { # METHOD PATH [curl arguments]
    m=$1 p=$2; shift 2
    curl -sS --noproxy '*' -o "$R/api.out" -w '%{http_code}' -X "$m" \
        --unix-socket "$R/control.sock" "$@" "http://localhost$p" >"$R/api.code"
    [ "$(cat "$R/api.code")" = 200 ] || { cat "$R/api.out" >&2; return 1; }
}

# UB=ubapp: the build with applications; see tools/app.py.
if [ "${UB:-ub}" = ubapp ]; then
    modules=$L/ubapp/${1:-}/build/lib/unit/modules
else
    modules=$R
fi

configure() { # THREADS
    if [ "${UB:-ub}" = ubapp ]; then
        cat >"$R/conf.json" <<END
{
  "settings": {"listen_threads": $1, "http": {"max_body_size": 67108864}},
  "listeners": {
    "127.0.0.1:$BASE": {"pass": "routes"},
    "127.0.0.1:$((BASE + 1))": {"pass": "routes", "tls": {"certificate": "lab", "http2": true}}
  },
  "routes": [
    {"match": {"uri": "/proxy/*"}, "action": {"rewrite": "/index.php", "proxy": "http://127.0.0.1:$BASE"}},
    {"match": {"uri": "/return"}, "action": {"return": 204}},
    {"match": {"uri": "/deny", "source": "127.0.0.1"}, "action": {"return": 403}},
    {"match": {"uri": "*.php"}, "action": {"pass": "applications/php"}},
    {"action": {"share": "$R/share\$uri"}}
  ],
  "applications": {"php": {"type": "php", "root": "$L/tools/app/php", "processes": 4,
                           "user": "$(id -un)", "group": "$(id -gn)"}},
  "access_log": "$R/access.log"
}
END
        api PUT /config --data-binary "@$R/conf.json"
        return
    fi
    cat >"$R/conf.json" <<END
{
  "settings": {"listen_threads": $1},
  "listeners": {
    "127.0.0.1:$BASE": {"pass": "routes"},
    "127.0.0.1:$((BASE + 1))": {"pass": "routes", "tls": {"certificate": "lab"}}
  },
  "routes": [{"action": {"share": "$R/share\$uri"}}]
}
END
    api PUT /config --data-binary "@$R/conf.json"
}

# The processes of the tree that are alive, the main process first.
tree() {
    for p in "$1" $(cat "$R/tree" 2>/dev/null) $(ps -o pid= --ppid "$1"); do
        # A reused pid does not have this directory in its command or parent.
        s=$(ps -o stat= -p "$p" 2>/dev/null) || continue
        case $s in Z*) continue ;; esac
        case $(ps -o args= -p "$p") in
            *"$R/"*|unit:*) echo "$p" ;;
        esac
    done | awk '!seen[$0]++'
}

case $verb in
start)
    [ $# -ge 2 ] || usage
    pair=$1 mode=$2; shift 2
    bin=$L/${UB:-ub}/$pair/build/sbin/unitd
    [ -x "$bin" ] || { echo "no $bin, run build-unit.sh" >&2; exit 1; }
    if [ -f "$R/pid" ] && [ -n "$(tree "$(cat "$R/pid")")" ]; then
        echo "$name runs already" >&2; exit 1
    fi
    BASE=${BASE:-15000}
    [ "$BASE" -ge 15000 ] && [ "$BASE" -le 15097 ] \
        || { echo "BASE must be in 15000-15097" >&2; exit 2; }

    rm -rf "$R"
    mkdir -p "$R/state" "$R/tmp" "$R/share"
    echo "$BASE" >"$R/base"
    for n in 0 100 1000 10000 1000000 10485760; do
        head -c $n /dev/zero | tr '\0' x >"$R/share/$n"
    done

    if [ "$mode" != off ]; then
        set -- "NXT_H3LAB_PORT=$((BASE + 2))" "NXT_H3LAB_MODE=$mode" \
            "NXT_H3LAB_CERT=$L/lab/cert.pem" "NXT_H3LAB_KEY=$L/lab/key.pem" \
            "NXT_H3LAB_STATS_TRIGGER=$R/stats.trigger" \
            "NXT_H3LAB_STATS_FILE=$R/stats.json" "$@"
        [ "${UB:-ub}" = ub ] || set -- "NXT_H3LAB_APP=$((BASE + 1))" "$@"
    fi

    # Root stays root: the key and the statistics file need no other rights.
    # shellcheck disable=SC2086
    env "$@" setsid ${NOBPF:+bin/nobpf $NOBPF} "$bin" --no-daemon --pid "$R/pid" --log "$R/unit.log" \
        --control "unix:$R/control.sock" --statedir "$R/state" \
        --tmpdir "$R/tmp" --modulesdir "$modules" \
        --user "$(id -un)" --group "$(id -gn)" </dev/null >"$R/stdout" 2>&1 &

    i=0
    until [ -S "$R/control.sock" ] && api GET /config 2>/dev/null; do
        i=$((i + 1))
        [ $i -lt 100 ] || { tail "$R/unit.log" "$R/stdout" >&2; exit 1; }
        sleep 0.1
    done
    cat "$L/lab/cert.pem" "$L/lab/key.pem" >"$R/bundle.pem"
    api PUT /certificates/lab --data-binary "@$R/bundle.pem"
    configure "${THREADS:-1}"

    ps -o pid= --ppid "$(cat "$R/pid")" >"$R/tree"

    if [ "$mode" != off ]; then
        i=0
        want=$(printf '%s\n' "$@" | sed -n 's/^NXT_H3LAB_WORKERS=//p')
        want=${want:-1}
        [ "$want" -le "${THREADS:-1}" ] || want=${THREADS:-1}
        until [ "$(grep -c 'h3lab: ready' "$R/unit.log")" -ge "$want" ]; do
            i=$((i + 1))
            [ $i -lt 50 ] || { tail "$R/unit.log" >&2; exit 1; }
            sleep 0.1
        done
        grep -o 'h3lab: ready.*' "$R/unit.log"
    fi
    echo "pid $(cat "$R/pid"), http $BASE, https $((BASE + 1)), udp $((BASE + 2))"
    ;;

stats)
    : >"$R/stats.trigger"
    i=0
    while [ -e "$R/stats.trigger" ]; do
        i=$((i + 1))
        [ $i -lt 40 ] || { echo "no answer to the trigger" >&2; exit 1; }
        sleep 0.05
    done
    tail -2 "$R/stats.json"
    ;;

reconf)
    BASE=$(cat "$R/base")
    configure "${1:-1}"
    ;;

stop)
    pid=$(cat "$R/pid" 2>/dev/null || cat "$R/pid.last")
    echo "$pid" >"$R/pid.last"
    ps -o pid= --ppid "$pid" >"$R/tree" || :
    all=$(tree "$pid")
    [ -n "$all" ] || { echo "$name does not run" >&2; exit 1; }
    kill -TERM "$pid"
    i=0
    while [ -n "$(tree "$pid")" ]; do
        i=$((i + 1))
        if [ $i -ge 100 ]; then
            left=$(tree "$pid")
            echo "not stopped after 10 s, KILL:" $left >&2
            # shellcheck disable=SC2086
            kill -KILL $left
            exit 1
        fi
        sleep 0.1
    done
    [ -f "$R/stats.json" ] && grep '"tag":"exit' "$R/stats.json"
    grep -E '\[(alert|emerg|crit)\]|Sanitizer' "$R/unit.log" >&2 || :
    echo stopped
    ;;
*) usage ;;
esac
