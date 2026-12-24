"""h3test.py PORT: protocol checks with aioquic, an independent client."""
import asyncio, ssl, sys
from aioquic.asyncio import connect
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.buffer import encode_uint_var as v
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated, StreamReset, StopSendingReceived

port = int(sys.argv[1])

class C(QuicConnectionProtocol):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.h3 = None; self.got = {}; self.done = {}; self.term = None; self.reset = {}; self.stop = {}
        self.closed_ev = asyncio.Event()
    def quic_event_received(self, e):
        if isinstance(e, ConnectionTerminated):
            self.term = e.error_code; self.closed_ev.set()
            for f in self.done.values():
                if not f.done(): f.set_result(False)
        if isinstance(e, StreamReset):
            self.reset[e.stream_id] = e.error_code
            if e.stream_id in self.done and not self.done[e.stream_id].done(): self.done[e.stream_id].set_result(False)
        if isinstance(e, StopSendingReceived): self.stop[e.stream_id] = e.error_code
        if self.h3:
            for h in self.h3.handle_event(e):
                g = self.got.setdefault(h.stream_id, [None, 0])
                if isinstance(h, HeadersReceived): g[0] = dict(h.headers)
                if isinstance(h, DataReceived): g[1] += len(h.data)
                if getattr(h, "stream_ended", False) and h.stream_id in self.done and not self.done[h.stream_id].done(): self.done[h.stream_id].set_result(True)
    def start(self): self.h3 = H3Connection(self._quic)
    def hdr(self, path, m=b"GET"):
        return [(b":method", m), (b":scheme", b"https"), (b":authority", b"localhost"), (b":path", path.encode()), (b"user-agent", b"Test UA (x) 1.0"), (b"x-odd", b"\x01\xff~ value")]
    async def get(self, path, body=None, wait=True, t=15):
        s = self._quic.get_next_available_stream_id()
        self.done[s] = asyncio.get_event_loop().create_future()
        self.h3.send_headers(s, self.hdr(path, b"POST" if body else b"GET"), end_stream=body is None)
        if body: self.h3.send_data(s, body, end_stream=True)
        self.transmit()
        if not wait: return s
        await asyncio.wait_for(self.done[s], t)
        return self.got.get(s)

def conn(**k):
    c = QuicConfiguration(is_client=True, alpn_protocols=["h3"], **k)
    c.verify_mode = ssl.CERT_NONE
    return connect("127.0.0.1", port, configuration=c, create_protocol=C)

res = []
def check(n, ok, info=""):
    res.append(ok); print("ok  " if ok else "FAIL", n, info)

async def expect(name, code, f, stream=False):
    async with conn() as c:
        c.start()
        r = f(c); c.transmit()
        try: await asyncio.wait_for(c.closed_ev.wait(), 1.5 if not stream else 0.5)
        except asyncio.TimeoutError: pass
        if stream:
            check(name, code in (c.reset.get(r), c.stop.get(r)) and c.term is None, (c.reset, c.stop, c.term))
            check(name + ", connection lives", (await c.get("/5"))[1] == 5)
        else:
            check(name, c.term == code, hex(c.term) if c.term is not None else "still open")

def raw(b, fin=False, uni=False):
    def f(c):
        s = c._quic.get_next_available_stream_id(is_unidirectional=uni)
        c._quic.send_stream_data(s, b, fin); return s
    return f

async def main():
    async with conn() as c:
        c.start()
        for n in (0, 1, 100, 1199, 16384, 16385, 100000, 5000000):
            g = await c.get(f"/{n}")
            check(f"GET /{n}", g and g[1] == n and g[0][b":status"] == b"200" and int(g[0][b"content-length"]) == n, g and g[0] if n == 0 else "")
        check("server settings", c.h3._received_settings is not None, c.h3._received_settings)
        g = await c.get("/77", body=b"z" * 300000); check("POST 300 kB", g and g[1] == 77)
        ids = [await c.get("/3000", wait=False) for _ in range(300)]
        await asyncio.wait_for(asyncio.gather(*[c.done[i] for i in ids]), 15)
        check("300 streams", all(c.got[i][1] == 3000 for i in ids))
        for k in range(5):
            c._quic.request_key_update(); g = await c.get("/50000"); check(f"key update {k}", g and g[1] == 50000)
        for i in range(200):
            s = await c.get("/4000000", wait=False)
            if i % 3 == 0: await asyncio.sleep(0.001)
            if i % 2: c._quic.stop_stream(s, 0x10c)
            else: c._quic.reset_stream(s, 0x10c); c._quic.stop_stream(s, 0x10c)
            c.transmit()
        g = await c.get("/123"); check("after 200 cancelled streams", g and g[1] == 123)
        c._quic.change_connection_id(); g = await c.get("/1234"); check("other connection id", g and g[1] == 1234)
    # slow HEADERS: byte by byte
    async with conn() as c:
        c.start(); s = c._quic.get_next_available_stream_id(); c.done[s] = asyncio.get_event_loop().create_future()
        _, b = c.h3._encoder.encode(s, c.hdr("/321"))
        fr = v(0x21 + 0x1f * 4) + v(3) + b"abc" + v(1) + v(len(b)) + b
        for x in fr: c._quic.send_stream_data(s, bytes([x])); c.transmit(); await asyncio.sleep(0.001)
        c._quic.send_stream_data(s, b"", True); c.transmit()
        await asyncio.wait_for(c.done[s], 5); check("HEADERS byte by byte, after a grease frame", c.got[s][1] == 321)
    for cs in ("AES_256_GCM_SHA384", "CHACHA20_POLY1305_SHA256"):
        from aioquic.tls import CipherSuite
        async with conn(cipher_suites=[CipherSuite[cs]]) as c:
            c.start(); g = await c.get("/100000"); check(cs, g and g[1] == 100000)
    await expect("DATA before HEADERS", 0x105, raw(b"\x00\x01x"))
    await expect("SETTINGS on a request stream", 0x105, raw(b"\x04\x00"))
    await expect("second control stream", 0x103, raw(b"\x00\x04\x00", uni=True))
    await expect("push stream", 0x103, raw(b"\x01\x00", uni=True))
    await expect("control stream closed", 0x104, lambda c: c._quic.send_stream_data(c.h3._local_control_stream_id, b"", True))
    await expect("encoder stream inserts", 0x201, lambda c: c._quic.send_stream_data(c.h3._local_encoder_stream_id, b"\xc0\x01a"))
    await expect("dynamic table reference", 0x200, raw(b"\x01\x03\x02\x00\x80", True))
    await expect("static index 99", 0x200, raw(b"\x01\x04\x00\x00\xff\x24", True))
    await expect("truncated frame", 0x106, raw(b"\x01\x20\x00\x00", True))
    await expect("no :path", 0x10e, raw(b"\x01\x04\x00\x00\xd1\xd7", True), stream=True)
    await expect("empty request", 0x10d, raw(b"", True), stream=True)
    await expect("unknown uni stream", 0x103, raw(b"\x40\x54abc", uni=True), stream=True)
    await asyncio.gather(*[one(i) for i in range(60)])
    print(sum(res), "of", len(res))

async def one(i):
    async with conn() as c:
        c.start(); g = await c.get(f"/{i * 997}")
        if not (g and g[1] == i * 997): check(f"parallel {i}", False)

asyncio.run(main())
