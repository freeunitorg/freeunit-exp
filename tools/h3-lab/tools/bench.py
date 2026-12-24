#!/usr/bin/env python3
"""bench.py: one measurement, one JSON line on stdout.

  bench.py --pid PID [--thread REGEX | --tid TID] --cpus 2,3 [options] -- \\
      bin/h2load --h3 -D 5 --warm-up-time 1 -c 8 -m 16 -t 2 https://127.0.0.1:P/100

The command must be h2load; bench.py adds --output-file.  h2load wants whole
numbers with a unit: 500ms, not 0.5.

Window of the /proc counters:
  -D   from "Main benchmark duration is started" to "... is over": handshakes
       and warm-up are outside.  Use --warm-up-time.
  -n   from before the start to after the exit: handshakes are inside.

cpu_us_per_req is the CPU time of the selected threads (default: all threads
of PID) / requests done.  CPU time is from schedstat (ns); the user/system
split is from stat (10 ms ticks).

Exit code 1, "ok": false and "errors" when a request failed, a status is not
2xx, a connection failed, hangs or did no request, bodies are short, h2load printed
an error, or the server died.  Then the numbers must not be used.
"warnings" do not fail the run: client near saturation, shared CPUs, UDP
receive buffer drops ("host" counts other users of the machine too).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

TICK = os.sysconf("SC_CLK_TCK")


def cpuset(s):
    out = set()
    for p in s.split(","):
        a, _, b = p.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def snap(pid):
    """{tid: counters} and the time of the snapshot."""
    r = {}
    t = time.monotonic()
    try:
        tids = os.listdir(f"/proc/{pid}/task")
    except OSError:
        return t, r
    for tid in tids:
        d = f"/proc/{pid}/task/{tid}/"
        try:
            with open(d + "schedstat") as f:
                run, wait, _ = map(int, f.read().split())
            with open(d + "stat") as f:
                s = f.read()
            with open(d + "status") as f:
                st = f.read()
        except OSError:
            continue                    # the thread has just ended
        name = s[s.index("(") + 1:s.rindex(")")]
        f = s[s.rindex(")") + 2:].split()
        r[int(tid)] = {
            "name": name, "run": run, "wait": wait,
            "u": int(f[11]), "s": int(f[12]),
            "vol": int(re.search(r"^voluntary_ctxt_switches:\s*(\d+)", st, re.M)[1]),
            "inv": int(re.search(r"^nonvoluntary_ctxt_switches:\s*(\d+)", st, re.M)[1]),
            "cpus": re.search(r"^Cpus_allowed_list:\s*(\S+)", st, re.M)[1],
        }
    return t, r


def host():
    with open("/proc/net/snmp") as f:
        u = [l.split() for l in f if l.startswith("Udp:")]
    with open("/proc/stat") as f:
        c = f.readline().split()
    return {"rcvbuf": int(u[1][u[0].index("RcvbufErrors")]),
            "steal": int(c[8])}


def udp_drops(pid):
    """Datagrams dropped at the UDP sockets that PID holds."""
    ino, n = set(), 0
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                l = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if l.startswith("socket:["):
                ino.add(l[8:-1])
        for name in ("udp", "udp6"):
            with open(f"/proc/{pid}/net/{name}") as f:
                next(f)
                n += sum(int(c[12]) for c in map(str.split, f) if c[9] in ino)
    except OSError:
        pass
    return n


def delta(a, b):
    zero = dict.fromkeys(("run", "wait", "u", "s", "vol", "inv"), 0)
    out = {}
    for tid, y in b.items():
        x = a.get(tid, zero)
        out[tid] = {
            "name": y["name"],
            "cpu_s": round((y["run"] - x["run"]) / 1e9, 6),
            "user_s": round((y["u"] - x["u"]) / TICK, 2),
            "sys_s": round((y["s"] - x["s"]) / TICK, 2),
            "runq_wait_s": round((y["wait"] - x["wait"]) / 1e9, 6),
            "ctx_vol": y["vol"] - x["vol"],
            "ctx_invol": y["inv"] - x["inv"],
        }
    return out


def pct(v, q):
    if not v:
        return None
    k = max(0, min(len(v) - 1, int(q * len(v) + 0.999999) - 1))
    return round(v[k] * 1e6, 1)


def opt(cmd, *names):
    """Last value of an h2load option, or None."""
    val = None
    for i, a in enumerate(cmd):
        for n in names:
            if a == n and i + 1 < len(cmd):
                val = cmd[i + 1]
            elif n.startswith("--") and a.startswith(n + "="):
                val = a[len(n) + 1:]
            elif not n.startswith("--") and a.startswith(n) and len(a) > 2 \
                    and a[1] != "-":
                val = a[2:]
    return val


def main():
    ap = argparse.ArgumentParser(
        usage="bench.py --pid PID [options] -- h2load ARGS",
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--tid", type=int, action="append", default=[])
    ap.add_argument("--thread", help="regex for the thread name (comm)")
    ap.add_argument("--cpus", required=True, help="CPU set of the client: 2,3 or 1-3")
    ap.add_argument("--label", default="")
    ap.add_argument("--expect-size", type=int,
                    help="body size; default: the number in a URL like /100")
    ap.add_argument("--no-size-check", action="store_true")
    ap.add_argument("--allow-stall", action="store_true",
                    help="-D: a connection silent for half of the window is no error")
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--raw", help="keep h2load's own JSON (all samples) here")
    ap.add_argument("--env", action="append", default=[], metavar="K=V",
                    help="environment of h2load, e.g. H2LOAD_NO_GRO=1")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no client command")

    errors, warnings = [], []
    cpus = cpuset(a.cpus)
    timed = opt(cmd, "-D", "--duration") is not None
    clients = int(opt(cmd, "-c", "--clients") or 1)
    streams = int(opt(cmd, "-m", "--max-concurrent-streams") or 1)
    threads = int(opt(cmd, "-t", "--threads") or 1)

    size = a.expect_size
    if size is None and not a.no_size_check:
        urls = [x for x in cmd if re.match(r"https?://", x)]
        sizes = {m[1] if (m := re.search(r"//[^/]+/(\d+)(?:\?.*)?$", u)) else None
                 for u in urls}
        if len(sizes) != 1 or None in sizes:
            ap.error("body size not known from the URL: give --expect-size N"
                     " or --no-size-check")
        size = int(sizes.pop())

    if a.raw:
        raw = a.raw
    else:
        fd, raw = tempfile.mkstemp(prefix="bench-", suffix=".json")
        os.close(fd)

    env = dict(os.environ, **dict(e.split("=", 1) for e in a.env))
    full = ["stdbuf", "-oL"] + cmd[:1] + ["--output-file=" + raw] + cmd[1:]

    def pick(d):
        return {t: v for t, v in d.items()
                if (not a.tid or t in a.tid)
                and (not a.thread or re.search(a.thread, v["name"]))}

    t0, s0 = snap(a.pid)
    if not pick(s0):
        sys.exit(f"bench.py: no such server thread (pid {a.pid})")
    h0, u0, c0 = host(), udp_drops(a.pid), {}
    t1 = s1 = h1 = None

    try:
        p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, env=env, text=True,
                             preexec_fn=lambda: os.sched_setaffinity(0, cpus))
    except OSError as e:
        sys.exit(f"bench.py: {e}")
    killer = threading.Timer(a.timeout, p.kill)
    killer.start()
    err = []
    et = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
    et.start()
    out, started, over, silence = [], 0, 0, -1

    # h2load's threads end at once after the window, so the last snapshot of
    # the client is taken by polling.
    poll = threading.Event()
    client = {}

    def watch():
        while not poll.wait(0.02):
            t, s = snap(p.pid)
            if len(s) >= len(c0):
                client["t"], client["s"] = t, s

    for line in p.stdout:
        # The first thread that starts opens the window, the first that ends
        # closes it: all of them run the same time, a few us apart.
        if timed and line.startswith("Main benchmark duration is started"):
            started += 1
            if started == 1:
                t0, s0 = snap(a.pid)
                ct0, c0 = snap(p.pid)
                h0, u0 = host(), udp_drops(a.pid)
                threading.Thread(target=watch, daemon=True).start()
        elif timed and line.startswith("Main benchmark duration is over"):
            over += 1
            if over == 1:
                t1, s1 = snap(a.pid)
                h1, u1 = host(), udp_drops(a.pid)
                poll.set()
        elif timed and line.startswith("Lab: longest silence"):
            silence = max(silence, int(line.split()[3]))
        out.append(line)
    _, status, ru = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    if not timed:
        t1, s1 = snap(a.pid)
        h1, u1 = host(), udp_drops(a.pid)
    if killer.finished.is_set():
        errors.append(f"timeout after {a.timeout} s, h2load killed")
    killer.cancel()
    et.join(5)

    if p.returncode != 0:
        errors.append(f"h2load exit code {p.returncode}")
    err = [e.strip() for e in err if e.strip()]
    if err:
        errors.append("h2load stderr: " + " | ".join(err[:5]))
    if timed and s1 is None:
        errors.append("h2load never reached the end of the main duration")
    r = {"ok": False, "label": a.label, "cmd": " ".join(cmd),
         "client_cpus": sorted(cpus), "time": int(time.time())}

    m = None
    try:
        with open(raw) as f:
            m = json.load(f)["measurements"]
    except (OSError, ValueError, KeyError) as e:
        errors.append(f"no h2load result: {e!r}")
    if not a.raw:
        os.unlink(raw)

    if m and s1 is not None:
        q, tr, pf = m["requests"], m["traffic"], m["performance"]
        # The duration of -D is the nominal one, the same that h2load uses.
        dur = q["succeeded"] / m["request_per_second"] \
            if m["request_per_second"] > 0 else 0
        done, good = q["done"], q["succeeded"]
        body = tr["data"]
        lat = sorted(pf["request"]["samples"])
        r.update({
            "mode": "duration" if timed else "count",
            "duration_s": round(dur, 4), "window_s": round(t1 - t0, 4),
            "connections": clients, "streams": streams, "client_threads": threads,
            "done": done, "succeeded": good, "failed": q["failed"],
            "errored": q["errored"], "timeout": q["timeout"],
            "status": m["requests"].get("status_codes") or m.get("status_codes"),
            "req_s": round(m["request_per_second"], 1),
            "body_mb_s": round(body / dur / 1e6, 3) if dur else 0,
            "body_bytes": body,
            "lat_us": {
                "mean": round(sum(lat) / len(lat) * 1e6, 1) if lat else None,
                "p50": pct(lat, .5), "p90": pct(lat, .9), "p99": pct(lat, .99),
                "p99.9": pct(lat, .999), "max": pct(lat, 1),
                "samples": len(lat)},
        })
        cn = pf["connect"]["samples"]
        if not timed and cn:
            r["connect_us"] = {"mean": round(sum(cn) / len(cn) * 1e6, 1),
                               "max": round(max(cn) * 1e6, 1)}
        if "udp_datagram" in m:
            g = pf["gro_packets"]["samples"]
            r["quic"] = {"dgrams_sent": m["udp_datagram"]["sent"],
                         "dgrams_recv": m["udp_datagram"]["recv"],
                         "lost_by_client": sum(pf["packets_lost"]["samples"]),
                         "gro_mean": round(sum(g) / len(g), 2) if g else None}

        if done == 0 or good == 0:
            errors.append("no request was answered")
        for k in ("failed", "errored", "timeout"):
            if q[k]:
                errors.append(f"{q[k]} requests {k}")
        if good != done:
            errors.append(f"{done - good} answers were not a success")
        st = r["status"] or {}
        for k in ("3xx", "4xx", "5xx"):
            if st.get(k):
                errors.append(f"{st[k]} answers {k}")
        if not timed:
            n = int(opt(cmd, "-n", "--requests") or 1)
            if done != n:
                errors.append(f"{done} of {n} requests done")
        per = pf["request_per_second"]["samples"]
        if len(per) != clients or (per and min(per) <= 0):
            bad = clients - sum(1 for x in per if x > 0)
            errors.append(f"{bad} of {clients} connections completed no request")
        if per and min(per) > 0:
            r["conn_req_s"] = {"min": round(min(per), 2), "max": round(max(per), 2)}
        if timed and silence >= 0:
            r["longest_silence_ms"] = silence
            if silence > 500 * (t1 - t0) and not a.allow_stall:
                errors.append(f"a connection had no answer for the last"
                              f" {silence} ms: it hangs (--allow-stall if the"
                              " answers are that slow)")
        if size is not None and done:
            diff = body - done * size
            r["size"] = size
            # -D cuts requests at both ends of the window: at most one body
            # per stream is counted without its request, or the reverse.
            slack = clients * streams * size if timed else 0
            if abs(diff) > slack:
                errors.append(f"body bytes {body}, expected {done * size}"
                              f" +- {slack}: wrong or short answers")
            if diff and abs(diff) > done * size * 0.05:
                warnings.append("requests cut by the window are over 5 % of the"
                                " data: use a longer -D or -n")

        d = delta(s0, s1)
        sel = pick(d)
        gone = set(s0) - set(s1)
        if not sel:
            errors.append("the server thread is gone")
        elif gone & set(pick(s0)):
            warnings.append(f"{len(gone)} server threads ended in the window")
        cpu = sum(v["cpu_s"] for v in sel.values())
        r["server"] = {
            "cpu_s": round(cpu, 6),
            "cpu_pct": round(100 * cpu / (t1 - t0), 1),
            "cpu_us_per_req": round(cpu * 1e6 / done, 3) if done else None,
            "cpu_ns_per_byte": round(cpu * 1e9 / body, 4) if body else None,
            "ctx_vol": sum(v["ctx_vol"] for v in sel.values()),
            "ctx_invol": sum(v["ctx_invol"] for v in sel.values()),
            "runq_wait_s": round(sum(v["runq_wait_s"] for v in sel.values()), 6),
            "threads": {str(t): v for t, v in d.items()
                        if t in sel or v["cpu_s"] > 0},
        }
        if timed:
            cd = [0]
            if client:
                cd = [v["cpu_s"] / (client["t"] - ct0)
                      for v in delta(c0, client["s"]).values()]
            ccpu, busy = sum(cd) * (t1 - t0), max(cd)
        else:
            ccpu = ru.ru_utime + ru.ru_stime
            busy = ccpu / threads / dur if dur else 0
        r["client"] = {"cpu_s": round(ccpu, 4),
                       "busiest_thread_pct": round(100 * busy, 1)}
        spct = max((v["cpu_s"] for v in sel.values()), default=0) / (t1 - t0)
        if busy > .9 and spct < .9:
            warnings.append("the client is the bottleneck: more -t and --cpus")
        if threads > len(cpus):
            warnings.append("more client threads than client CPUs")
        shared = {c for t in sel for c in cpuset(s1[t]["cpus"])} & cpus
        if shared:
            warnings.append(f"server may run on client CPUs {sorted(shared)}")
        r["udp_drops"] = {"server_sockets": u1 - u0,
                          "host": h1["rcvbuf"] - h0["rcvbuf"]}
        r["steal_s"] = round((h1["steal"] - h0["steal"]) / TICK, 2)
        if u1 - u0:
            warnings.append("receive buffer drops at the server's UDP sockets")
        if h1["rcvbuf"] - h0["rcvbuf"] > u1 - u0:
            warnings.append("receive buffer drops at other UDP sockets of this"
                            " host: the client or a neighbour")

    r["ok"] = not errors
    r["errors"], r["warnings"] = errors, warnings
    print(json.dumps(r))
    if errors:
        print("bench.py: RUN FAILED: " + "; ".join(errors), file=sys.stderr)
        tail = "".join(out[-12:])
        if not m:
            print(tail, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
