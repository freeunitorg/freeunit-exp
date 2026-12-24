//! QUIC (quinn-proto) and HTTP/3 without I/O.  The same code is compiled as a
//! native library and as a WebAssembly guest; `Env` holds the differences.
//!
//! One call of `Core::run()` takes a batch of datagrams and answers, and leaves
//! a list of datagram trains (UDP_SEGMENT layout) in the arena.

pub mod abi;
mod h3s;
#[cfg(feature = "tls")]
pub mod tls;

use abi::*;
use bytes::{Bytes, BytesMut};
use h3s::{Err as H3Err, Got};
use quinn_proto as q;
use q::crypto::{AeadKey, CryptoError, HandshakeTokenKey, HmacKey};
use q::{ConnectionHandle, DatagramEvent, Dir, Endpoint, Event, StreamEvent, StreamId, VarInt};
use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, VecDeque};
use std::hash::{BuildHasherDefault, Hasher};
use std::mem::ManuallyDrop;
use std::net::{Ipv6Addr, SocketAddr};
use std::sync::Arc;
use std::time::{Duration, Instant};

pub trait Env: 'static {
    /// Kept with every connection.
    type Tag: 'static;

    fn server_crypto(&self) -> Arc<dyn q::crypto::ServerConfig>;
    /// Called right after a connection was accepted.
    fn tag(&mut self) -> Self::Tag;
    /// Packets of known connections, before any of them is processed.
    fn pre_add(&mut self, tag: &Self::Tag, dgram: &[u8]);
    fn pre_run(&mut self);
    fn pre_select(&mut self, i: usize);
    fn pre_end(&mut self);
    /// Up to `len` bytes of the response body from `off`.
    fn body(&self, off: usize, len: usize) -> Bytes;
    /// Test trigger (LAB_TRAP=1).
    fn crash(&self, how: &[u8]);
}

pub struct Config {
    pub gso: bool,
    pub traps: bool,
    pub idle_ms: u32,
    pub reset_key: [u8; 32],
}

#[derive(Default)]
struct IdHasher(u64);

impl Hasher for IdHasher {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, _: &[u8]) {
        unreachable!()
    }
    fn write_u64(&mut self, v: u64) {
        self.0 = (v >> 2 ^ v << 61).wrapping_mul(0x9e37_79b9_7f4a_7c15).rotate_left(26);
    }
}

type StreamMap = HashMap<u64, Stream, BuildHasherDefault<IdHasher>>;

struct Stream {
    rx: h3s::Rx,
    rx_done: bool,
    tx_done: bool,
    answered: bool,
    chunk: Bytes, // next bytes to write
    off: u64,     // of the body, after `chunk`
    size: u64,
}

struct Conn<T> {
    c: q::Connection,
    tag: T,
    gen_: u64,
    dirty: bool,
    armed: Option<Instant>, // the entry in the heap that counts
    ready: bool,            // the control stream is open
    closing: bool,
    uni: h3s::Uni,
    streams: StreamMap,
}

struct Pending {
    ch: usize,
    gen_: u64,
    id: StreamId,
}

pub struct Core<E: Env> {
    env: E,
    traps: bool,
    ep: Endpoint,
    conns: Vec<Option<Box<Conn<E::Tag>>>>,
    next_gen: u64,
    dirty: VecDeque<usize>,
    heap: BinaryHeap<Reverse<(Instant, usize)>>,
    t0: Instant,
    ns0: u64,

    pending: Vec<Option<Pending>>, // requests without an answer, by token
    free_tokens: Vec<u32>,

    rx: Vec<BytesMut>,
    evs: Vec<(ConnectionHandle, q::ConnectionEvent)>,
    inline_: Box<[u8]>,
    arena: ManuallyDrop<Vec<u8>>,
    used: usize,
    reqs: Vec<Req>,
    tx: Vec<Tx>,
    pub ctl: Box<Ctl>,
}

struct Hmac([u8; 32]);

impl HmacKey for Hmac {
    fn sign(&self, data: &[u8], out: &mut [u8]) {
        use hmac::Mac;
        let mut m = hmac::Hmac::<sha2::Sha256>::new_from_slice(&self.0).unwrap();
        m.update(data);
        out.copy_from_slice(&m.finalize().into_bytes());
    }
    fn signature_len(&self) -> usize {
        32
    }
    fn verify(&self, data: &[u8], sig: &[u8]) -> Result<(), CryptoError> {
        use hmac::Mac;
        let mut m = hmac::Hmac::<sha2::Sha256>::new_from_slice(&self.0).unwrap();
        m.update(data);
        m.verify_slice(sig).map_err(|_| CryptoError)
    }
}

/// No Retry and no NEW_TOKEN here, so every token is wrong.
struct NoTokens;

impl HandshakeTokenKey for NoTokens {
    fn aead_from_hkdf(&self, _: &[u8]) -> Box<dyn AeadKey> {
        Box::new(NoTokens)
    }
}

impl AeadKey for NoTokens {
    fn seal(&self, _: &mut Vec<u8>, _: &[u8]) -> Result<(), CryptoError> {
        Err(CryptoError)
    }
    fn open<'a>(&self, _: &'a mut [u8], _: &[u8]) -> Result<&'a mut [u8], CryptoError> {
        Err(CryptoError)
    }
}

fn to_sock(a: &Addr) -> SocketAddr {
    let ip = Ipv6Addr::from(a.ip);
    if a.v6 != 0 {
        SocketAddr::new(ip.into(), a.port)
    } else {
        SocketAddr::new(ip.to_ipv4_mapped().unwrap_or(std::net::Ipv4Addr::UNSPECIFIED).into(), a.port)
    }
}

fn from_sock(a: &SocketAddr, ecn: u8) -> Addr {
    let (ip, v6) = match a {
        SocketAddr::V4(x) => (x.ip().to_ipv6_mapped().octets(), 0),
        SocketAddr::V6(x) => (x.ip().octets(), 1),
    };
    Addr { ip, port: a.port(), v6, ecn, _pad: 0 }
}

/// One call of poll_transmit() never needs more than this.
const TX_ROOM: usize = 65536;

fn list<T>(v: &[T]) -> List {
    List { addr: v.as_ptr() as usize as u64, n: v.len() as u64 }
}

pub fn list_of<T>(v: &[T]) -> List {
    list(v)
}

impl<E: Env> Core<E> {
    pub fn new(env: E, cfg: &Config, now: u64) -> Box<Self> {
        let mut t = q::TransportConfig::default();
        t.max_concurrent_bidi_streams(VarInt::from_u32(100))
            .max_concurrent_uni_streams(VarInt::from_u32(16))
            .stream_receive_window(VarInt::from_u32(256 << 10))
            .receive_window(VarInt::from_u32(1 << 20))
            .send_window(4 << 20)
            .datagram_receive_buffer_size(None)
            .enable_segmentation_offload(cfg.gso)
            .max_idle_timeout(Some(VarInt::from_u32(cfg.idle_ms).into()));

        let mut sc = q::ServerConfig::new(env.server_crypto(), Arc::new(NoTokens));
        sc.transport_config(Arc::new(t));

        let mut ec = q::EndpointConfig::new(Arc::new(Hmac(cfg.reset_key)));
        ec.min_reset_interval(Duration::from_millis(1));
        // Not the hashed CIDs: a new instance must answer the packets of the
        // old one with a stateless reset.
        ec.cid_generator(|| Box::new(q::RandomConnectionIdGenerator::default()));

        let ep = Endpoint::new(Arc::new(ec), Some(Arc::new(sc)), true, None);

        let ctl = unsafe { Box::<Ctl>::new_zeroed().assume_init() };
        let mut s = Box::new(Core {
            env,
            traps: cfg.traps,
            ep,
            conns: Vec::new(),
            next_gen: 1,
            dirty: VecDeque::new(),
            heap: BinaryHeap::new(),
            t0: Instant::now(),
            ns0: now,
            pending: Vec::new(),
            free_tokens: Vec::new(),
            rx: (0..RXV).map(|_| BytesMut::with_capacity(RXBUF)).collect(),
            evs: Vec::new(),
            inline_: vec![0; INLINE_CAP].into_boxed_slice(),
            arena: ManuallyDrop::new(Vec::with_capacity(TXARENA + TX_ROOM)),
            used: 0,
            reqs: Vec::new(),
            tx: Vec::new(),
            ctl,
        });
        s.ctl.inline_addr = s.inline_.as_ptr() as usize as u64;
        s.publish();
        s
    }

    fn publish(&mut self) {
        for (b, a) in self.rx.iter_mut().zip(self.ctl.rx_buf.iter_mut()) {
            *a = b.spare_capacity_mut().as_mut_ptr() as usize as u64;
        }
        self.ctl.reqs = list(&self.reqs);
        self.ctl.tx = list(&self.tx);
        self.ctl.deadline = match self.heap.peek() {
            Some(Reverse((t, _))) => self.ns0 + t.saturating_duration_since(self.t0).as_nanos() as u64,
            None => u64::MAX,
        };
    }

    /// Lets `f` append one datagram train to the arena.  quinn wants an empty
    /// Vec, so it gets one that covers the free part of the arena.
    fn with_buf(&mut self, f: impl FnOnce(&mut Self, &mut Vec<u8>) -> Option<q::Transmit>) -> bool {
        let used = self.used;
        let room = self.arena.capacity() - used;
        debug_assert!(room >= TX_ROOM);
        let p = unsafe { self.arena.as_mut_ptr().add(used) };
        let mut v = ManuallyDrop::new(unsafe { Vec::from_raw_parts(p, 0, room) });
        let t = f(self, &mut v);
        // A reallocation would have freed a part of the arena.
        if v.as_ptr() != p.cast_const() || v.capacity() != room {
            std::process::abort();
        }
        let Some(t) = t else { return false };
        if t.size == 0 {
            return false;
        }
        self.tx.push(Tx {
            to: from_sock(&t.destination, t.ecn.map_or(0, |e| e as u8)),
            addr: p as usize as u64,
            len: t.size as u32,
            seg: t.segment_size.unwrap_or(t.size) as u32,
        });
        self.used = (used + t.size + 63) & !63;
        true
    }

    fn room(&self) -> bool {
        self.used <= TXARENA
    }

    pub fn run(&mut self, flags: u32, now_ns: u64, n_rx: usize, n_resp: usize) {
        let now = self.t0 + Duration::from_nanos(now_ns.saturating_sub(self.ns0));
        let no_tx = flags & F_NO_TX != 0;

        self.reqs.clear();
        // While the socket is blocked the host still owns the trains.
        let base = self.used;
        if !no_tx {
            self.used = 0;
            self.tx.clear();
        }
        let keep = self.tx.len();

        for i in 0..n_resp.min(RESPV) {
            let r = self.ctl.resp[i];
            self.respond(&r);
        }
        if n_rx > 0 {
            self.receive(now, n_rx.min(RXV));
        }
        self.timers(now);

        if no_tx {
            // Stateless answers of a blocked socket are lost.
            self.tx.truncate(keep);
            self.used = base;
        } else if self.reqs.is_empty() || flags & F_FORCE_TX != 0 {
            self.transmit(now);
        }
        self.ctl.more = u32::from(!no_tx && !self.room());
        self.ctl.want_tx = u32::from(!self.dirty.is_empty());
        self.publish();
    }

    fn receive(&mut self, now: Instant, n: usize) {
        let mut evs = std::mem::take(&mut self.evs);

        for i in 0..n {
            let m = self.ctl.rx[i];
            let len = (m.len as usize).min(RXBUF);
            let seg = if m.seg == 0 { len } else { m.seg as usize };
            let from = to_sock(&m.from);
            let ecn = q::EcnCodepoint::from_bits(m.from.ecn);

            // The host (the kernel in fact) wrote into the spare capacity.
            let b = &mut self.rx[i];
            unsafe { b.set_len(len) };
            let mut data = b.split_to(len);

            while !data.is_empty() {
                let d = data.split_to(seg.min(data.len()));
                self.datagram(now, from, ecn, d, &mut evs);
            }
        }

        self.env.pre_run();
        for (i, (ch, ev)) in evs.drain(..).enumerate() {
            self.env.pre_select(i);
            if let Some(c) = self.conns.get_mut(ch.0).and_then(|c| c.as_mut()) {
                c.c.handle_event(ev);
                self.mark(ch.0);
            }
        }
        self.env.pre_end();
        self.evs = evs;

        for b in &mut self.rx[..n] {
            // Takes the same memory again if nobody kept a part of it.
            b.reserve(RXBUF);
        }
        self.process();
    }

    fn datagram(
        &mut self,
        now: Instant,
        from: SocketAddr,
        ecn: Option<q::EcnCodepoint>,
        d: BytesMut,
        evs: &mut Vec<(ConnectionHandle, q::ConnectionEvent)>,
    ) {
        if !self.room() {
            return;
        }
        let raw: *const [u8] = &d[..];
        self.with_buf(|s, buf| match s.ep.handle(now, from, None, ecn, d, buf)? {
            DatagramEvent::ConnectionEvent(ch, ev) => {
                if let Some(c) = s.conns.get(ch.0).and_then(|c| c.as_ref()) {
                    // The event owns the bytes until handle_event().
                    s.env.pre_add(&c.tag, unsafe { &*raw });
                    evs.push((ch, ev));
                }
                None
            }
            DatagramEvent::NewConnection(inc) => {
                buf.clear();
                match s.ep.accept(inc, now, buf, None) {
                    Ok((ch, c)) => {
                        s.insert(ch.0, c);
                        None
                    }
                    Err(e) => e.response,
                }
            }
            DatagramEvent::Response(t) => Some(t),
        });
    }

    fn insert(&mut self, i: usize, c: q::Connection) {
        if self.conns.len() <= i {
            self.conns.resize_with(i + 1, || None);
        }
        let tag = self.env.tag();
        self.conns[i] = Some(Box::new(Conn {
            c,
            tag,
            gen_: self.next_gen,
            dirty: false,
            armed: None,
            ready: false,
            closing: false,
            uni: h3s::Uni::default(),
            streams: StreamMap::default(),
        }));
        self.next_gen += 1;
        self.ctl.conns += 1;
        self.ctl.conns_now += 1;
        self.mark(i);
    }

    fn mark(&mut self, i: usize) {
        if let Some(Some(c)) = self.conns.get_mut(i) {
            if !c.dirty {
                c.dirty = true;
                self.dirty.push_back(i);
            }
        }
    }

    /// Application events of all marked connections; they stay marked.
    fn process(&mut self) {
        let mut k = 0;
        while k < self.dirty.len() {
            let i = self.dirty[k];
            k += 1;
            self.app_events(i);
        }
    }

    fn app_events(&mut self, i: usize) {
        let Some(Some(c)) = self.conns.get_mut(i) else { return };
        let mut lost = false;

        while let Some(ev) = c.c.poll() {
            match ev {
                Event::Connected => {
                    if let Some(id) = c.c.streams().open(Dir::Uni) {
                        let _ = c.c.send_stream(id).write(h3s::CONTROL);
                        c.ready = true;
                    }
                }
                Event::Stream(StreamEvent::Opened { dir }) => {
                    while let Some(id) = c.c.streams().accept(dir) {
                        c.streams.insert(
                            id.into(),
                            Stream {
                                rx: h3s::Rx::new(dir == Dir::Uni),
                                rx_done: false,
                                tx_done: dir == Dir::Uni,
                                answered: false,
                                chunk: Bytes::new(),
                                off: 0,
                                size: 0,
                            },
                        );
                        Self::read(&self.env, self.traps, c, i, id, &mut self.pending, &mut self.free_tokens, &mut self.reqs);
                    }
                }
                Event::Stream(StreamEvent::Readable { id }) => {
                    Self::read(&self.env, self.traps, c, i, id, &mut self.pending, &mut self.free_tokens, &mut self.reqs);
                }
                Event::Stream(StreamEvent::Writable { id }) => Self::write(&self.env, c, id),
                Event::Stream(StreamEvent::Stopped { id, .. }) => {
                    if id.dir() == Dir::Uni {
                        c.fail(h3s::CLOSED_CRITICAL_STREAM);
                    } else {
                        c.kill(id, h3s::NO_ERROR);
                    }
                }
                Event::ConnectionLost { .. } => lost = true,
                _ => (),
            }
        }
        if lost {
            // Late answers find no stream; their tokens are freed then.
            c.streams = StreamMap::default();
            c.closing = true;
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn read(
        env: &E,
        traps: bool,
        c: &mut Conn<E::Tag>,
        i: usize,
        id: StreamId,
        pending: &mut Vec<Option<Pending>>,
        free: &mut Vec<u32>,
        reqs: &mut Vec<Req>,
    ) {
        let key = u64::from(id);
        let Some(s) = c.streams.get_mut(&key) else { return };
        if s.rx_done || c.closing {
            return;
        }
        let mut path = None;
        let mut refuse = false;
        let mut err = None;
        let mut reset = false;
        {
            let mut rs = c.c.recv_stream(id);
            let Ok(mut chunks) = rs.read(true) else { return };
            loop {
                match chunks.next(usize::MAX) {
                    Ok(Some(d)) => match s.rx.feed(&mut c.uni, &d.bytes) {
                        Ok(Some(Got::Request(p))) => path = Some(p),
                        Ok(Some(Got::Refuse)) => refuse = true,
                        Ok(None) => (),
                        Err(e) => {
                            err = Some(e);
                            break;
                        }
                    },
                    Ok(None) => {
                        s.rx_done = true;
                        err = s.rx.fin().err();
                        break;
                    }
                    Err(q::ReadError::Blocked) => break,
                    Err(q::ReadError::Reset(_)) => {
                        reset = true;
                        s.rx_done = true;
                        break;
                    }
                }
            }
            let _ = chunks.finalize();
        }
        let critical = s.rx.critical();
        match err {
            Some(H3Err::Conn(code)) => return c.fail(code),
            Some(H3Err::Stream(code)) => return c.kill(id, code),
            None => (),
        }
        if reset {
            if critical {
                c.fail(h3s::CLOSED_CRITICAL_STREAM);
            } else {
                c.kill(id, 0x10c); // H3_REQUEST_CANCELLED
            }
            return;
        }
        if refuse {
            let _ = c.c.recv_stream(id).stop(VarInt::from_u32(h3s::STREAM_CREATION_ERROR));
            c.streams.remove(&key);
            return;
        }
        if let Some(p) = path {
            if traps && matches!(&p[..], b"/trap" | b"/oom" | b"/spin" | b"/oob") {
                env.crash(&p);
            }
            let size = parse_size(&p);
            let e = Some(Pending { ch: i, gen_: c.gen_, id });
            let token = match free.pop() {
                Some(t) => {
                    pending[t as usize] = e;
                    u64::from(t)
                }
                None => {
                    pending.push(e);
                    pending.len() as u64 - 1
                }
            };
            reqs.push(Req { token, size });
        } else if s.rx_done && s.tx_done {
            c.streams.remove(&key);
        }
    }

    fn respond(&mut self, r: &Resp) {
        let Some(p) = self.pending.get_mut(r.token as usize).and_then(|p| p.take()) else { return };
        self.free_tokens.push(r.token as u32);

        let Some(Some(c)) = self.conns.get_mut(p.ch) else { return };
        if c.gen_ != p.gen_ {
            return;
        }
        let Some(s) = c.streams.get_mut(&u64::from(p.id)) else { return };
        if s.answered {
            return;
        }
        let (off, len) = (r.inline_off as usize, r.inline_len as usize);
        let body = self.inline_.get(off..off.saturating_add(len)).unwrap_or(&[]);
        let mut v = Vec::with_capacity(80 + body.len());
        h3s::answer(&mut v, r.status, r.size);
        v.extend_from_slice(body);
        s.answered = true;
        s.off = body.len() as u64;
        s.size = r.size;
        s.chunk = v.into();
        Self::write(&self.env, c, p.id);
        self.mark(p.ch);
    }

    /// Gives the stream to quinn until flow control or the send window stops
    /// it; StreamEvent::Writable brings us back.
    fn write(env: &E, c: &mut Conn<E::Tag>, id: StreamId) {
        let key = u64::from(id);
        let Some(s) = c.streams.get_mut(&key) else { return };
        if !s.answered || s.tx_done {
            return;
        }
        let mut ss = c.c.send_stream(id);
        loop {
            if s.chunk.is_empty() {
                if s.off >= s.size {
                    let _ = ss.finish();
                    s.tx_done = true;
                    if s.rx_done {
                        c.streams.remove(&key);
                    }
                    return;
                }
                s.chunk = env.body(s.off as usize, (s.size - s.off) as usize);
                s.off += s.chunk.len() as u64;
            }
            match ss.write_chunks(std::slice::from_mut(&mut s.chunk)) {
                Ok(w) if w.chunks == 1 => s.chunk = Bytes::new(),
                Ok(_) => (), // quinn has cut off what it took
                Err(q::WriteError::Blocked) => return,
                Err(_) => return c.kill(id, h3s::NO_ERROR),
            }
        }
    }

    fn timers(&mut self, now: Instant) {
        while let Some(&Reverse((t, i))) = self.heap.peek() {
            if t > now {
                break;
            }
            self.heap.pop();
            let Some(Some(c)) = self.conns.get_mut(i) else { continue };
            if c.armed != Some(t) {
                continue; // an old entry
            }
            c.armed = None;
            match c.c.poll_timeout() {
                Some(d) if d <= now => {
                    c.c.handle_timeout(now);
                    self.mark(i);
                }
                Some(d) => {
                    c.armed = Some(d);
                    self.heap.push(Reverse((d, i)));
                }
                None => (),
            }
        }
        self.process();
    }

    fn transmit(&mut self, now: Instant) {
        while self.room() {
            let Some(i) = self.dirty.pop_front() else { return };
            let Some(Some(c)) = self.conns.get_mut(i) else { continue };

            let mut drained = false;
            while let Some(ev) = c.c.poll_endpoint_events() {
                drained |= ev.is_drained();
                if let Some(ev) = self.ep.handle_event(ConnectionHandle(i), ev) {
                    c.c.handle_event(ev);
                }
            }
            if drained {
                self.conns[i] = None;
                self.ctl.conns_now -= 1;
                continue;
            }

            let max = (65000 / usize::from(c.c.current_mtu())).clamp(1, 64);
            let mut done = false;
            // A few trains, then the next connection.
            for _ in 0..4 {
                if !self.room() {
                    break;
                }
                if !self.with_buf(|s, buf| s.conns[i].as_mut()?.c.poll_transmit(now, max, buf)) {
                    done = true;
                    break;
                }
            }

            let Some(Some(c)) = self.conns.get_mut(i) else { continue };
            if !done {
                self.dirty.push_back(i);
                continue;
            }
            c.dirty = false;
            if let Some(t) = c.c.poll_timeout() {
                // An entry that fires too early finds the new time by itself,
                // so later deadlines cost nothing here.
                if c.armed.is_none_or(|a| t < a) {
                    c.armed = Some(t);
                    self.heap.push(Reverse((t, i)));
                }
            }
        }
    }

    /// CONNECTION_CLOSE for everybody (end of the server).
    pub fn close_all(&mut self, now_ns: u64) {
        let now = self.t0 + Duration::from_nanos(now_ns.saturating_sub(self.ns0));
        for i in 0..self.conns.len() {
            if let Some(c) = &mut self.conns[i] {
                c.c.close(now, VarInt::from_u32(h3s::NO_ERROR), Bytes::new());
                self.mark(i);
            }
        }
    }
}

impl<T> Conn<T> {
    fn fail(&mut self, code: u32) {
        if !self.closing {
            self.closing = true;
            self.c.close(Instant::now(), VarInt::from_u32(code), Bytes::new());
            self.streams = StreamMap::default();
        }
    }

    /// Ends both directions of a request stream; a late answer finds nothing.
    fn kill(&mut self, id: StreamId, code: u32) {
        if let Some(s) = self.streams.remove(&u64::from(id)) {
            let code = VarInt::from_u32(code);
            if !s.tx_done {
                let _ = self.c.send_stream(id).reset(code);
            }
            if !s.rx_done {
                let _ = self.c.recv_stream(id).stop(code);
            }
        }
    }
}

/// Like lab_parse_size().
fn parse_size(p: &[u8]) -> u64 {
    let mut n = 0u64;
    for c in p.iter().skip(1).take_while(|c| c.is_ascii_digit()) {
        n = n * 10 + u64::from(c - b'0');
        if n > BODY_MAX {
            return BODY_MAX;
        }
    }
    n
}
