#!/usr/bin/env python3
"""Are the records of the prototype the same bytes as those of master (text, object) and of PR 196 (json)?
Times, the duration and the request ID are masked.  same.py"""
import re, signal, socket, sys, time
sys.path.insert(0, '/s')
from unitlib import *
UA = 'Mozilla/5.0 (X11; Linux x86_64)'
REQ = [
 b'GET / HTTP/1.1\r\nHost: a\r\n\r\n',
 b'GET /a%0Ab%22c%5C%01/%E2%82%AC/%FF%C0%80/x?arg=1&x=%0A%22&sig=secret&Signature=&b=2&AWSAccessKeyId=zz HTTP/1.1\r\nHost: www.example.com\r\nUser-Agent: ' + UA.encode() + b'\r\nReferer: http://e/?"q"\\\r\n\r\n',
 b'GET /raw\xff\xc3\xa9\xed\xa0\x80\xe2\x80\xa8"\\ HTTP/1.1\r\nHost: b\r\nUser-Agent: \x80\t"\\\x7f tab\t\xf0\x9f\x98\x80 \xf0\x9f\x98\r\nReferer: \r\nCookie: a=b; s="x"\r\n\r\n',
 b'POST /' + b'p' * 3000 + b'?' + b'q"' * 700 + b' HTTP/1.0\r\nHost: c\r\nContent-Length: 0\r\nUser-Agent: 1234567"\r\n\r\n',
 b'GET /404x HTTP/1.1\r\nHost: d\r\nUser-Agent: \xc3\r\n\r\n', b'BROKEN\r\n\r\n', b'GET / HTTP/1.1\r\nHost: a b\r\n\r\n',
]
FMT = {
 'text': [None, '$uri|$arg_x|${dollar}|$$|$cookie_s|$header_user_agent|"é"', 'constant', '$status', '$request_id $request_id', '$method$host$request_uri $request_id', '$response_header_server $response_header_content_length x\ny $header_cookie'],
 'object': [OBJ, {}, {"a\"b": "x\"$uri\"", "é": "$header_user_agent - $header_referer", "const": "a\tb", "n": "$status", "empty": ""}],
 'json': ["json"],
}
FMT['text'][1] = '$uri|$arg_x|${dollar}|$cookie_s|$header_user_agent|"é"'
def mask(b):
    b = re.sub(rb'\d\d/[A-Z][a-z]{2}/\d{4}:\d\d:\d\d:\d\d [+-]\d{4}', b'TIME', b)
    b = re.sub(rb'"timestamp":"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z"', b'"timestamp":"RFC3339"', b)
    b = re.sub(rb'("unit.request.duration":"?)\d+\.\d{3}', rb'\1D', b)
    return re.sub(rb'[0-9a-f]{32}', b'ID', b)
def run(binary, fmts, extra):
    out = []; p = start(binary)
    for i, f in enumerate(fmts):
        path = '/tmp/same-%s-%d.log' % (binary, i)
        if os.path.exists(path): os.unlink(path)
        c = config(1, 'off', ''); c['routes'] = [{"match": {"uri": "/404x"}, "action": {"return": 404}}, {"action": {"return": 200}}]
        c['access_log'] = {"path": path}
        if f is not None: c['access_log']['format'] = f
        c['access_log'].update(extra); put(c)
        for q in REQ:
            s = socket.create_connection(('127.0.0.1', 8080)); s.sendall(q); s.settimeout(2); s.recv(65536); s.close(); time.sleep(.03)
        time.sleep(.1); out.append(mask(open(path, 'rb').read()))
    p.send_signal(signal.SIGQUIT); p.wait(); return out
bad = 0
for kind, ref in (('text', 'master'), ('object', 'master'), ('json', 'pr196')):
    a = run(ref, FMT[kind], {})
    for extra in ({}, {"buffer": 0}, {"buffer": 65536, "overflow": "wait"}):
        b = run('proto', FMT[kind], extra)
        for f, x, y in zip(FMT[kind], a, b):
            ok = x == y; bad += not ok
            print('same ' if ok else 'DIFF ', kind, extra, len(x), 'bytes', x.count(b'\n'), 'lines', str(f)[:50])
            if not ok:
                for l, m in zip(x.split(b'\n'), y.split(b'\n')):
                    if l != m: print('   ref  ', l[:300]); print('   proto', m[:300])
print('differences:', bad)
