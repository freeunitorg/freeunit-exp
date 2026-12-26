import ctypes, json, os, random, subprocess
def cut(p, a, b):
    s = open(p).read(); i = s.index(a); return s[i:s.index(b, i)]
src = '''#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <sys/types.h>
typedef unsigned char u_char; typedef uint32_t nxt_uint_t_; typedef struct { size_t length; u_char *start; } nxt_str_t; typedef intptr_t nxt_int_t; typedef uintptr_t nxt_uint_t; typedef void nxt_mp_t;
#define nxt_fast_path(x) (x)
#define nxt_slow_path(x) (x)
#define nxt_memcpy memcpy
#define nxt_length(s) (sizeof(s) - 1)
#define nxt_mp_nget(m, n) malloc(n)
#define NXT_OK 0
#define NXT_ERROR -1
static inline u_char *nxt_cpymem(void *d, const void *s, size_t n) { return (u_char *) memcpy(d, s, n) + n; }
static uint32_t nxt_utf8_decode2(const u_char **start, const u_char *end);
'''
def fn(p, a): return cut(p, a, '\n}\n') + '\n}\n'
U = '/t/master/src/nxt_utf8.c'
src += fn(U, 'uint32_t\nnxt_utf8_decode(const') + fn(U, 'static uint32_t\nnxt_utf8_decode2(') + fn(U, 'nxt_int_t\nnxt_utf8_sanitize(')
src += cut('/t/master/src/nxt_conf.c', 'static u_char *\nnxt_conf_json_escape(u_char *dst, u_char *src, size_t size)\n{', '\n}\n') + '\n}\n'
src += cut('/t/proto/src/nxt_access_log_format.c', '#define NXT_ACCESS_LOG_ONES', '\n    return p;\n}\n') + '\n    return p;\n}\n'
src += '''size_t neu(u_char *d, const u_char *s, size_t n) { return nxt_access_log_json_escape(d, s, n) - d; }
size_t old(u_char *d, u_char *s, size_t n) { nxt_str_t a = { n, s }, b; nxt_utf8_sanitize(0, &b, &a); return nxt_conf_json_escape(d, b.start, b.length) - d; }
'''
open('/tmp/e.c', 'w').write(src); subprocess.run(['gcc', '-O2', '-w', '-shared', '-fPIC', '-o', '/tmp/e.so', '/tmp/e.c'], check=True); L = ctypes.CDLL('/tmp/e.so')
def f(fn, b):
    o = ctypes.create_string_buffer(len(b) * 6 + 1); fn.restype = ctypes.c_size_t; i = ctypes.create_string_buffer(b, len(b) + 1); n = fn(o, i, ctypes.c_size_t(len(b))); return o.raw[:n]
d = json.load(open('/v/json-access-log-escape-vectors.json')); n = bad = 0
for v in d['vectors']:
    k = {x.lower(): x for x in v}
    raw = v.get('own', v.get('input')); exp = v.get('expect', v.get('expected'))
    un = lambda x: __import__('re').sub(rb'\\x([0-9a-fA-F]{2})', lambda m: bytes([int(m.group(1), 16)]), x.encode())
    dec = lambda x: bytes.fromhex(x['hex']) if isinstance(x, dict) and 'hex' in x else x.encode('utf-8', 'surrogateescape') if isinstance(x, str) else bytes(x)
    raw = un(raw)
    if exp is None: print('not for this function:', v['id']); continue
    exp = un(exp)
    n += 1
    if f(L.neu, raw) != exp: bad += 1; print('vector', v.get('name', v.get('id')), raw, f(L.neu, raw), exp, 'master:', f(L.old, raw))
print('vectors', n, 'different', bad)
r = random.Random(1); pool = [b'"', b'\\', b'\n', b'\x00', b'\x1f', b'\x7f', b'\x80', b'\xff', b'\xc3\xa9', b'\xe2\x82\xac', b'\xed\xa0\x80', b'\xf0\x9f\x98\x80', b'\xf0\x9f', b'\xc0\x80', b'a', b'bcdefgh', b' ']; bad = 0; changed = 0
for i in range(300000):
    b = b''.join(r.choice(pool) if r.random() < .5 else bytes([r.randrange(256)]) if r.random() < .3 else b'x' * r.randrange(9) for _ in range(r.randrange(12)))
    changed += f(L.old, b) != b
    if f(L.neu, b) != f(L.old, b): bad += 1; print(b, f(L.neu, b), f(L.old, b)) if bad < 4 else None
print('random 300000, of them changed by the escape', changed, '; different', bad)
