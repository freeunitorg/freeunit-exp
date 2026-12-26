#!/usr/bin/env python3
"""equiv_test.py: the compiled renderer must write the same bytes as the code it replaces.

Sends the same requests (headers with a quote, a backslash, a tab, valid and invalid UTF-8, a long value, a query
with signature keys) to four servers and compares the records:
  master object format        against  prototype object format with "compiled": true
  PR 196 "format": "json"     against  prototype "format": "json" with "compiled": true
The time, the request id and the duration differ by nature and are masked.
"""
import sys, os, time, json, socket, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ut

OBJ = {"remote_addr": "$remote_addr", "time_local": "$time_local", "request_line": "$request_line", "status": "$status",
       "body_bytes_sent": "$body_bytes_sent", "referer": "$header_referer", "user_agent": "$header_user_agent",
       "mixed \"key\"\t": "a\"b $method c\\d $header_x_none e", "uri": "$uri", "arg": "$arg_q", "const": "plain \"text\"\n"}
REQS = [
    b'GET / HTTP/1.1\r\nHost: a\r\n\r\n',
    b'GET /p?q=1&sig=abc&X-Amz-Signature=zz&k= HTTP/1.1\r\nHost: example.com\r\nUser-Agent: curl/8.5.0\r\nReferer: http://e.com/\r\n\r\n',
    b'GET /x%20y?sig= HTTP/1.1\r\nHost: a\r\nUser-Agent: q"uote\\back\tslash\r\nReferer: \xd0\x9f\xd1\x80\xd0\xb8\xd0\xb2\xd0\xb5\xd1\x82 \xe2\x82\xac \xf0\x9f\x98\x80\r\n\r\n',
    b'GET /bad?q=%0A%22 HTTP/1.1\r\nHost: a\r\nUser-Agent: \xff\xfe lone \xc3 trunc \xe2\x82 sur \xed\xa0\x80 over \xc0\x80 end\x7f\r\nReferer: 1234567\x80\r\n\r\n',
    b'GET /long HTTP/1.1\r\nHost: a\r\nUser-Agent: ' + b'A' * 3000 + b'"' + b'B' * 5 + b'\r\n\r\n',
    b'POST /post HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\nUser-Agent: 12345678\r\n\r\nabc',
    b'GET /?Signature=s&sig=1&AWSAccessKeyId=k&x=1&X-Goog-Signature=g&X-Amz-Credential=c&X-Amz-Security-Token=t HTTP/1.1\r\nHost: a\r\nUser-Agent: 1234567"\r\n\r\n',
    b'GET /? HTTP/1.1\r\nHost: a\r\n\r\n',
    b'GET /e HTTP/1.1\r\nHost: a\r\nUser-Agent:\r\nReferer:\r\n\r\n',
]

def run(tree, access_log):
    log = '/tmp/access.log'
    if os.path.exists(log): os.unlink(log)
    p = ut.start(tree)
    access_log = dict(access_log); access_log['path'] = log
    ut.conf(access_log, threads=1)
    for rq in REQS:
        s = socket.create_connection(('127.0.0.1', 8080)); s.sendall(rq); s.settimeout(1)
        try: s.recv(4096)
        except socket.timeout: pass
        s.close()
    time.sleep(0.3)
    p.send_signal(3); p.wait()
    data = open(log, 'rb').read()
    data = re.sub(rb'"timestamp":"[^"]*"', b'"timestamp":"T"', data)
    data = re.sub(rb'"time_local":"[^"]*"', b'"time_local":"T"', data)
    data = re.sub(rb'"unit.request.id":"[0-9a-f]{32}"', b'"unit.request.id":"I"', data)
    data = re.sub(rb'"unit.request.duration":[0-9.]+', b'"unit.request.duration":0', data)
    return data.split(b'\n')

def cmp(name, a, b):
    ok = (a == b)
    print("%-55s %s (%d records)" % (name, "SAME BYTES" if ok else "DIFFERENT", len(a) - 1))
    if not ok:
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y: print("  record %d:\n   old %r\n   new %r" % (i, x[:400], y[:400]))
        if len(a) != len(b): print("  count %d against %d" % (len(a), len(b)))
    for l in b:
        if l: json.loads(l.decode('utf-8'))          # valid UTF-8 and valid JSON, or an exception
    return ok

r = cmp("object format: master against compiled", run('master', {"format": OBJ}), run('proto', {"format": OBJ, "compiled": True, "write": "sync"}))
r &= cmp("object format: master against compiled + async", run('master', {"format": OBJ}), run('proto', {"format": OBJ, "compiled": True}))
r &= cmp("OpenTelemetry record: PR 196 against compiled", run('pr196', {"format": "json"}), run('proto', {"format": "json", "compiled": True, "write": "sync"}))
sys.exit(0 if r else 1)
