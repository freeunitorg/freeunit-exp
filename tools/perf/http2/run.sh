#!/bin/sh

# Measures HTTP/1 before and after the protocol split, and HTTP/2.
#
#   run.sh check    say what is missing; changes nothing
#   run.sh          check, build, measure, clean up
#   run.sh tls      the same for one question: is HTTP/1 over TLS slower
#                   because of the split, or because the code lies elsewhere?
#   run.sh link     and the next one: what in a --h2 build makes it slower,
#                   the library or our code, when no HTTP/2 is used?
#   run.sh clean    only clean up, for example after a power cut
#
# Everything lives in $WORK (default: work/ beside this file), and the clean-up
# runs after a failure and after Ctrl-C too.  The results stay in results-*/.
#
# One measurement at a time: it takes the lock directory $LOCK, which the other
# benchmark scripts use too, and never removes the lock of somebody else.
#
# Settings: ROUNDS (8), SECS (5), CONNS (16), JOBS (all CPUs), WORK, FORCE=1
# (run on a busy machine), KEEP=1 (keep the builds), GIT_URL,
# LOCK, BENCH_LOCK_HELD=1 (the caller already has the lock), SYS (for tests).

set -eu

KIT=$(cd "$(dirname "$0")" && pwd)
WORK=${WORK:-$KIT/work}
GIT_URL=${GIT_URL:-https://github.com/freeunitorg/freeunit}

# "Before" is the commit of master under the branches; "after" is PR 1200.
BEFORE=93afde8f3c8c1d4a7081090af5fc6bdde0ff6f6a
AFTER=569dfa92675499a303d084fb0879c330e8bc3724

# The next commit of PR 1200, one TLS record per DATA frame, for "run.sh tls".
AFTER_TLS=68193ffaaf218aed79c123c782f4297e59078607

LOCK=${LOCK:-/tmp/fu-bench.lock}
SYS=${SYS:-/sys/devices/system/cpu}
BENCH_PID=
OUT=

MARK=$WORK/.made-by-http2-bench


say() {
    printf '%s\n' "== $*"
}


free_disk() {
    df -Pk "$KIT" | awk 'NR == 2 { printf "%d MB\n", $4 / 1024 }'
}


check() {
    missing=

    for tool in git make cc python3 openssl h2load; do
        command -v "$tool" > /dev/null 2>&1 || missing="$missing $tool"
    done

    if command -v cc > /dev/null 2>&1; then
        printf '%s\n' '#include <openssl/ssl.h>' \
            'int main(void) { return SSL_CTX_new(TLS_method()) == 0; }' \
            | cc -x c - -o /dev/null -lssl -lcrypto > /dev/null 2>&1 \
            || missing="$missing openssl-headers"

        printf '%s\n' '#include <nghttp2/nghttp2.h>' \
            'int main(void) { nghttp2_option *o; nghttp2_option_new(&o);' \
            'nghttp2_option_set_stream_reset_rate_limit(o, 1, 1);' \
            'nghttp2_option_set_max_continuations(o, 8); return 0; }' \
            | cc -x c - -o /dev/null -lnghttp2 > /dev/null 2>&1 \
            || missing="$missing nghttp2-headers(with-reset-limits)"
    fi

    if [ -n "$missing" ]; then
        say "missing:$missing"

        if command -v apk > /dev/null 2>&1; then
            echo "install: apk add --virtual .http2-bench git build-base" \
                 "linux-headers python3 openssl openssl-dev nghttp2" \
                 "nghttp2-dev pkgconf"
            echo "remove afterwards: apk del .http2-bench"
        elif command -v apt-get > /dev/null 2>&1; then
            echo "install: apt-get install git build-essential python3" \
                 "openssl libssl-dev nghttp2-client libnghttp2-dev pkgconf"
            echo "write down which of them are new, to remove them afterwards"
        fi

        return 1
    fi

    load=$(cut -d ' ' -f 1 /proc/loadavg)

    if [ -z "${FORCE:-}" ] \
       && awk -v l="$load" 'BEGIN { exit !(l > 0.5) }'
    then
        say "the load average is $load, something else runs here;" \
            "wait, or set FORCE=1"
        return 1
    fi

    say "all tools are here, load average $load, free disk $(free_disk)"
}


# Processes whose program file is in $WORK, and bench.py started for $WORK.

ours() {
    real=$(cd "$WORK" && pwd -P)

    for cmd in /proc/[0-9]*/cmdline; do
        case "$(tr '\0' ' ' 2> /dev/null < "$cmd" || :)" in
            "python3 -I $KIT/bench.py $WORK "*)
                pid=${cmd#/proc/}
                echo "${pid%/cmdline}"
                ;;
        esac
    done

    for exe in /proc/[0-9]*/exe; do
        case "$(readlink "$exe" 2> /dev/null || :)" in
            "$real"/*)
                pid=${exe#/proc/}
                echo "${pid%/exe}"
                ;;
        esac
    done
}


stop_ours() {
    for sig in TERM KILL; do
        pids=$(ours)
        [ -n "$pids" ] || return 0

        # shellcheck disable=SC2086
        kill -s "$sig" $pids 2> /dev/null || :
        sleep 1
    done
}


lock_take() {
    [ -z "${BENCH_LOCK_HELD:-}" ] || return 0

    if ! mkdir "$LOCK" 2> /dev/null; then
        say "somebody measures here, $LOCK is taken:"
        cat "$LOCK/owner" 2> /dev/null || echo "(no owner file)"
        return 1
    fi

    echo "http2-bench pid $$ $(date -u +%Y-%m-%dT%H:%MZ) $WORK" > "$LOCK/owner"
}


# Only the lock whose owner line ends with our $WORK is ours.

lock_drop() {
    case "$(cat "$LOCK/owner" 2> /dev/null || :)" in
        "http2-bench pid "*" $WORK")
            rm -f "$LOCK/owner"
            rmdir "$LOCK"
            ;;
    esac
}


# $WORK/freq has "file value" lines with the state before the run.

freq_set() {
    [ -w "$1" ] || return 0
    old=$(cat "$1")
    [ "$old" != "$2" ] || return 0
    echo "$1 $old" >> "$WORK/freq"
    echo "$2" > "$1" || :
}


freq_fix() {
    : > "$WORK/freq"

    for gov in "$SYS"/cpu[0-9]*/cpufreq/scaling_governor; do
        [ -e "$gov" ] && freq_set "$gov" performance
    done

    freq_set "$SYS"/intel_pstate/no_turbo 1

    if [ -s "$WORK/freq" ]; then
        say "CPU frequency: fixed for the run, will be set back"
    else
        say "CPU frequency: not changed (no control, no root," \
            "or already fixed)"
    fi
}


freq_restore() {
    [ -s "$WORK/freq" ] || return 0

    while read -r file old; do
        echo "$old" > "$file" || :

        if [ "$(cat "$file")" = "$old" ]; then
            echo "restored $file to $old"
        else
            echo "NOT RESTORED: $file must be $old"
        fi
    done < "$WORK/freq"
}


clean() {
    # A second signal must not stop the clean-up.
    trap '' INT TERM HUP
    say "clean-up"

    if [ ! -e "$MARK" ]; then
        echo "nothing to clean: $WORK is not from this script"
        lock_drop
        return 0
    fi

    if [ -n "$BENCH_PID" ]; then
        kill "$BENCH_PID" 2> /dev/null || :
        wait "$BENCH_PID" 2> /dev/null || :
    fi

    stop_ours
    left=$(ours)
    freq_restore

    if [ -n "${KEEP:-}" ]; then
        echo "KEEP is set: $WORK stays; \"run.sh clean\" removes it"
    else
        rm -rf "$WORK"
    fi

    lock_drop

    echo "processes left: ${left:-none}"
    [ -e "$WORK" ] && echo "files left: $WORK" || echo "files left: none"
    echo "free disk now: $(free_disk)"
    echo "results: ${OUT:-none from this run}"
}


build() {
    name=$1
    commit=$2
    shift 2

    say "building $name"
    mkdir "$WORK/$name"
    git init -q "$WORK/$name"
    git -C "$WORK/$name" fetch -q --depth 1 "$GIT_URL" "$commit"
    git -C "$WORK/$name" checkout -q FETCH_HEAD

    if grep -q NXT_H2P_MAX_REQUESTS "$WORK/$name/src/nxt_h2proto.h" 2> /dev/null
    then
        # The server closes a connection after so many requests, and h2load
        # does not open a new one.  Nothing else reads this limit.
        sed -i 's/^\(#define NXT_H2P_MAX_REQUESTS  *\).*/\11000000000/' \
            "$WORK/$name"/src/nxt_h2proto.[ch]
        grep -h '^#define NXT_H2P_MAX_REQUESTS .*1000000000$' \
            "$WORK/$name"/src/nxt_h2proto.[ch]
    fi

    (
        cd "$WORK/$name"
        ./configure --openssl --no-regex --no-pcre2 "$@"
        make -j "${JOBS:-$(getconf _NPROCESSORS_ONLN)}"
    ) > "$WORK/$name.log" 2>&1 || {
        tail -n 30 "$WORK/$name.log"
        say "the build of $name failed"
        exit 1
    }
}


# The same objects in the opposite order: "ld" takes them from the archive in
# its order, so every function of the server gets another address.

turned() {
    say "linking $1 in the opposite order as $1-turned"
    cp -a "$WORK/$1" "$WORK/$1-turned"

    (
        cd "$WORK/$1-turned"
        lib=$PWD/build/lib/libnxt.a
        nm -n build/sbin/unitd > ../order1
        ar t "$lib" | sed '1!G;h;$!d' > ../objects
        mkdir ../ar
        cd ../ar
        ar x "$lib"
        rm "$lib"
        # shellcheck disable=SC2046
        ar rcs "$lib" $(cat ../objects)
        cd "$WORK/$1-turned"
        make
        nm -n build/sbin/unitd > ../order2
        rm -r ../ar

        if cmp -s ../order1 ../order2; then
            echo "the order did not change"
            exit 1
        fi
    ) > "$WORK/$1-turned.log" 2>&1 || {
        tail -n 30 "$WORK/$1-turned.log"
        say "linking $1-turned failed"
        exit 1
    }
}


# A copy of a build whose unitd is linked with other libraries.

relinked() {
    from=$1
    name=$2
    old=$3
    new=$4

    say "linking $from as $name"
    cp -a "$WORK/$from" "$WORK/$name"

    (
        cd "$WORK/$name"
        rm build/sbin/unitd

        if [ "$name" = h2-stubs ]; then
            {
                echo '#include <stdlib.h>'
                nm -u build/src/nxt_h2proto.o \
                    | sed -n 's/^ *U \(nghttp2_[a-z0-9_]*\)$/\1/p' \
                    | sed 's/.*/void &(void) { abort(); }/'
            } > stubs.c
            cc -fPIC -w -fno-builtin -c stubs.c -o stubs.o
        fi

        sed -i "s|$old|$new|" build/Makefile
        make unitd

        if [ "$name" = h2-stubs ]; then
            ! ldd build/sbin/unitd | grep nghttp2
        else
            ldd build/sbin/unitd | grep nghttp2
        fi
    ) > "$WORK/$name.log" 2>&1 || {
        tail -n 30 "$WORK/$name.log"
        say "linking $name failed"
        exit 1
    }
}


# The same loadable module that a package would ship.

add_module() {
    say "building the HTTP/2 module of $1"

    (
        cd "$WORK/$1"
        ./configure http2
        make http2
        ls -l build/lib/unit/modules/http2.proto.so
    ) > "$WORK/$1-module.log" 2>&1 || {
        tail -n 30 "$WORK/$1-module.log"
        say "the module of $1 failed"
        exit 1
    }
}


SET=main

case "${1:-run}" in
    check)
        check
        exit
        ;;
    clean)
        clean
        exit
        ;;
    run)
        ;;
    tls | link)
        SET=$1
        ;;
    *)
        sed -n '3,24p' "$0"
        exit 2
        ;;
esac

check

if [ -e "$WORK" ]; then
    say "$WORK exists; use \"run.sh clean\" or another WORK"
    exit 1
fi

lock_take
say "free disk before: $(free_disk)"

trap clean EXIT
trap 'exit 130' INT TERM HUP

mkdir -p "$WORK"
: > "$MARK"

if [ "$SET" = main ]; then
    build before "$BEFORE"
    build after "$AFTER" --h2
    BUILT="before $BEFORE, after $AFTER (--h2, NXT_H2P_MAX_REQUESTS 1000000000)"
elif [ "$SET" = link ]; then
    build plain "$AFTER_TLS"
    build h2 "$AFTER_TLS" --h2
    build h2-module "$AFTER_TLS" --h2-module
    add_module h2-module
    relinked plain plain-library '-lcrypto' \
        '-lcrypto -Wl,--push-state,--no-as-needed -lnghttp2 -Wl,--pop-state'
    relinked h2 h2-stubs '-lnghttp2' stubs.o
    BUILT="all $AFTER_TLS; \"http2\" is off in every listener"
else
    build before "$BEFORE"
    build after "$AFTER_TLS" --h2
    build after-without-h2 "$AFTER_TLS"
    build old "$AFTER" --h2
    turned before
    turned after
    BUILT="before $BEFORE, after $AFTER_TLS, old $AFTER (after and old: --h2,"
    BUILT="$BUILT NXT_H2P_MAX_REQUESTS 1000000000)"
fi

OUT=$KIT/results-$SET-$(uname -m)-$(date -u +%Y%m%dT%H%MZ)
mkdir "$OUT"

freq_fix

python3 -I "$KIT/bench.py" "$WORK" "$OUT" \
    "${ROUNDS:-8}" "${SECS:-5}" "${CONNS:-16}" \
    "$BUILT" "$SET" &
BENCH_PID=$!
wait "$BENCH_PID"
BENCH_PID=
