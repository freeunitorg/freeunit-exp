//! lab_backend: all socket I/O, for the native core and for the guest.
//!
//! recvmmsg() writes straight into buffers that the core owns (for the guest:
//! into its linear memory), and sendmmsg() reads straight from its arena.

#[cfg(feature = "native")]
#[path = "native.rs"]
mod side;
#[cfg(feature = "wasm")]
#[path = "wasm.rs"]
mod side;

use h3core::abi::*;
use libc::{c_char, c_int, c_void};
use std::collections::HashSet;
use std::mem::{size_of, zeroed};
use std::ptr::{addr_of, null_mut};

#[repr(C)]
pub struct LabReq {
    size: usize,
    t0: u64,
    stream: *mut c_void, // our token
    dead: c_int,
    host: HostPriv,
}

#[repr(C, align(16))]
struct HostPriv([u8; 160]);

#[repr(C)]
#[derive(Default)]
pub struct LabStats {
    rx_calls: u64,
    rx_dgrams: u64,
    tx_calls: u64,
    tx_dgrams: u64,
    tx_blocked: u64,
    reqs: u64,
    conns: u64,
    conns_now: u64,
    timers: u64,
    late_ns: u64,
    late_max: u64,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct LabConf {
    fd: c_int,
    cert: *const c_char,
    key: *const c_char,
    gso: c_int,
    gro: c_int,
    rx_budget: c_int,
    on_request: extern "C" fn(*mut c_void, *mut LabReq),
    arg: *mut c_void,
}

#[repr(C)]
pub struct LabBackend {
    name: *const c_char,
    create: unsafe extern "C" fn(*const LabConf) -> *mut Srv,
    readable: unsafe extern "C" fn(*mut Srv) -> c_int,
    writable: unsafe extern "C" fn(*mut Srv),
    want_write: unsafe extern "C" fn(*mut Srv) -> c_int,
    deadline: unsafe extern "C" fn(*mut Srv) -> u64,
    timer: unsafe extern "C" fn(*mut Srv),
    respond: unsafe extern "C" fn(*mut Srv, *mut LabReq, c_int),
    flush: unsafe extern "C" fn(*mut Srv),
    stats: unsafe extern "C" fn(*mut Srv) -> *mut LabStats,
    destroy: unsafe extern "C" fn(*mut Srv),
}

unsafe impl Sync for LabBackend {}

unsafe extern "C" {
    static lab_body: *mut u8;
    static lab_backend_name: c_char; // char[], from blob.S
}

#[unsafe(no_mangle)]
pub static lab_backend: LabBackend = LabBackend {
    name: addr_of!(lab_backend_name),
    create,
    readable,
    writable,
    want_write,
    deadline,
    timer,
    respond,
    flush,
    stats,
    destroy,
};

pub struct Opts {
    cert: Vec<u8>,
    key: Vec<u8>,
    gso: bool,
    traps: bool,
    idle_ms: u32,
    reset_key: [u8; 32],
}

/// Bodies of up to this size go into the memory of the core with the answer.
#[cfg(feature = "native")]
const INLINE: usize = 1024;
#[cfg(feature = "wasm")]
const INLINE: usize = INLINE_MAX;

const TXV: usize = 64;
const TX_CMSG: usize = 32; // CMSG_SPACE(2) = 24, with room

#[repr(C, align(8))]
struct Cmsg([u8; TX_CMSG]);

pub struct Srv {
    conf: LabConf,
    st: LabStats,
    factory: side::Factory,
    guest: Option<side::Guest>,
    gso: bool,

    live: HashSet<*mut LabReq>, // given to the host, no answer yet
    resp: Vec<Resp>,
    tx: Vec<Tx>,
    tx_pos: usize,
    blocked: bool,
    more: bool,
    want_tx: bool,
    deadline: u64,
    conns_base: u64, // of instances that are gone
    restarts: u64,
    past: [u64; 5],

    hdr: Box<[libc::mmsghdr; RXV]>,
    iov: Box<[libc::iovec; RXV]>,
    from: Box<[libc::sockaddr_in6; RXV]>,
    ctl: Box<[Cmsg; RXV]>,
}

fn now() -> u64 {
    let mut t = unsafe { zeroed::<libc::timespec>() };
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) };
    t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64
}

fn errno() -> c_int {
    std::io::Error::last_os_error().raw_os_error().unwrap_or(0)
}

pub fn envi(n: &str, d: u32) -> u32 {
    std::env::var(n).ok().and_then(|v| v.parse().ok()).unwrap_or(d)
}

fn to_addr(s: &libc::sockaddr_in6) -> Addr {
    if i32::from(s.sin6_family) == libc::AF_INET {
        let s4 = unsafe { &*(s as *const _ as *const libc::sockaddr_in) };
        let ip = std::net::Ipv4Addr::from(u32::from_be(s4.sin_addr.s_addr));
        Addr { ip: ip.to_ipv6_mapped().octets(), port: u16::from_be(s4.sin_port), ..Default::default() }
    } else {
        Addr { ip: s.sin6_addr.s6_addr, port: u16::from_be(s.sin6_port), v6: 1, ..Default::default() }
    }
}

fn from_addr(a: &Addr) -> (libc::sockaddr_in6, u32) {
    let mut s = unsafe { zeroed::<libc::sockaddr_in6>() };
    if a.v6 != 0 {
        s.sin6_family = libc::AF_INET6 as u16;
        s.sin6_port = a.port.to_be();
        s.sin6_addr.s6_addr = a.ip;
        (s, size_of::<libc::sockaddr_in6>() as u32)
    } else {
        let s4 = unsafe { &mut *(&mut s as *mut _ as *mut libc::sockaddr_in) };
        s4.sin_family = libc::AF_INET as u16;
        s4.sin_port = a.port.to_be();
        s4.sin_addr.s_addr = u32::from_ne_bytes([a.ip[12], a.ip[13], a.ip[14], a.ip[15]]);
        (s, size_of::<libc::sockaddr_in>() as u32)
    }
}

/// Copies a list out of the memory of the core: the guest is not trusted, so
/// nothing is used after it was checked in place.
fn take<T: Copy>(g: &mut side::Guest, l: List, max: usize) -> Result<Vec<T>, String> {
    let n = l.n as usize;
    if n == 0 {
        return Ok(Vec::new());
    }
    if n > max || l.addr as usize % align_of::<T>() != 0 {
        return Err(format!("bad list: {n} entries"));
    }
    let p = g.bytes(l.addr, n * size_of::<T>())? as *const T;
    Ok(unsafe { std::slice::from_raw_parts(p, n) }.to_vec())
}

/// AWS-LC collects entropy at the first use, about 60 ms.  In the first
/// handshake a client would take that for the round trip time.
fn crypto_provider() -> rustls::crypto::CryptoProvider {
    let p = rustls::crypto::aws_lc_rs::default_provider();
    let _ = p.secure_random.fill(&mut [0; 32]);
    for g in &p.kx_groups {
        let _ = g.start();
    }
    p
}

impl Srv {
    /// The instance is gone (trap, or a list that makes no sense): forget
    /// everything that belonged to it and start a new one.
    fn restart(&mut self, why: &str) {
        self.restarts += 1;
        if self.restarts <= 10 || self.restarts.is_power_of_two() {
            eprintln!("guest failed ({} so far), new instance: {why}", self.restarts);
        }
        if let Some(mut g) = self.guest.take() {
            for (a, b) in self.past.iter_mut().zip(g.crossings()) {
                *a += b;
            }
            self.conns_base = self.st.conns;
            let _ = g.ctl();
        }
        for r in &self.live {
            unsafe { (**r).dead = 1 };
        }
        self.live.clear();
        self.resp.clear();
        self.tx.clear();
        self.tx_pos = 0;
        self.blocked = false;
        self.more = false;
        self.want_tx = false;
        self.st.conns_now = 0;
        self.start();
    }

    fn start(&mut self) {
        match self.factory.start(now()) {
            Ok(g) => {
                self.guest = Some(g);
                self.deadline = u64::MAX;
            }
            Err(e) => {
                eprintln!("no new instance: {e}");
                self.deadline = now() + 100_000_000; // try again then
            }
        }
    }

    /// One call of the core.  Returns the new requests.
    fn call(&mut self, flags: u32, n_rx: usize) -> Result<Vec<Req>, String> {
        let flags = flags | if self.blocked { F_NO_TX } else { 0 };
        let g = self.guest.as_mut().ok_or("no instance")?;

        // Answers with small bodies travel with the call.
        let n = self.resp.len().min(RESPV);
        if n > 0 {
            let c = g.ctl()?;
            let area = c.inline_addr;
            let mut used = 0usize;
            for (i, r) in self.resp[..n].iter_mut().enumerate() {
                let sz = r.size as usize;
                if sz > 0 && sz <= INLINE && used + sz <= INLINE_CAP {
                    r.inline_off = used as u32;
                    r.inline_len = sz as u32;
                    used += sz;
                }
                c.resp[i] = *r;
            }
            if used > 0 {
                let p = g.bytes(area, used)?;
                for r in &self.resp[..n] {
                    unsafe { p.add(r.inline_off as usize).copy_from_nonoverlapping(lab_body, r.inline_len as usize) };
                }
            }
        }

        g.run(flags, now(), n_rx, n)?;
        self.resp.drain(..n);
        g.seal()?;

        let c = g.ctl()?;
        let (reqs, tx) = (c.reqs, c.tx);
        self.deadline = c.deadline;
        self.more = c.more != 0;
        self.want_tx = c.want_tx != 0;
        self.st.conns = self.conns_base + c.conns;
        self.st.conns_now = c.conns_now;
        let reqs = take::<Req>(g, reqs, RXV * RXBUF)?;
        if flags & F_NO_TX == 0 {
            self.tx = take::<Tx>(g, tx, TXARENA / 32)?;
            self.tx_pos = 0;
            for t in &self.tx {
                if t.len == 0 || t.len > 65507 || t.seg == 0 || t.seg > t.len {
                    return Err(String::from("bad datagram train"));
                }
                g.bytes(t.addr, t.len as usize)?;
            }
        }
        Ok(reqs)
    }

    /// Sends what the core has left; false when the socket is full.
    fn send(&mut self) -> Result<bool, String> {
        let mut hdr: [libc::mmsghdr; TXV] = unsafe { zeroed() };
        let mut iov: [libc::iovec; TXV] = unsafe { zeroed() };
        let mut sa: [libc::sockaddr_in6; TXV] = unsafe { zeroed() };
        let mut ctl: [Cmsg; TXV] = [const { Cmsg([0; TX_CMSG]) }; TXV];

        while self.tx_pos < self.tx.len() {
            let g = self.guest.as_mut().ok_or("no instance")?;
            let n = (self.tx.len() - self.tx_pos).min(TXV);

            for i in 0..n {
                let t = &self.tx[self.tx_pos + i];
                // Checked again on purpose: call() has run no guest code since.
                let p = g.bytes(t.addr, t.len as usize)?;
                iov[i] = libc::iovec { iov_base: p.cast(), iov_len: t.len as usize };
                let (s, l) = from_addr(&t.to);
                sa[i] = s;
                let h = &mut hdr[i].msg_hdr;
                h.msg_name = (&raw mut sa[i]).cast();
                h.msg_namelen = l;
                h.msg_iov = &raw mut iov[i];
                h.msg_iovlen = 1;
                h.msg_control = null_mut();
                h.msg_controllen = 0;
                if t.seg < t.len && self.gso {
                    h.msg_control = (&raw mut ctl[i]).cast();
                    h.msg_controllen = unsafe { libc::CMSG_SPACE(2) } as usize;
                    unsafe {
                        let c = libc::CMSG_FIRSTHDR(h);
                        (*c).cmsg_level = libc::SOL_UDP;
                        (*c).cmsg_type = libc::UDP_SEGMENT;
                        (*c).cmsg_len = libc::CMSG_LEN(2) as usize;
                        (libc::CMSG_DATA(c) as *mut u16).write_unaligned(t.seg as u16);
                    }
                }
            }

            let first = self.tx[self.tx_pos];
            if first.seg < first.len && !self.gso {
                if !self.send_plain(&first, iov[0].iov_base.cast()) {
                    self.block();
                    return Ok(false);
                }
                self.tx_pos += 1;
                continue;
            }

            let r = unsafe { libc::sendmmsg(self.conf.fd, hdr.as_mut_ptr(), n as u32, 0) };
            self.st.tx_calls += 1;
            if r > 0 {
                for t in &self.tx[self.tx_pos..self.tx_pos + r as usize] {
                    self.st.tx_dgrams += u64::from(t.len.div_ceil(t.seg));
                }
                self.tx_pos += r as usize;
                continue;
            }
            match errno() {
                libc::EINTR => (),
                libc::EAGAIN | libc::ENOBUFS => {
                    self.block();
                    return Ok(false);
                }
                // No GSO on this path: go on without.
                libc::EIO | libc::EINVAL if first.seg < first.len => self.gso = false,
                _ => self.tx_pos += 1, // lost, like any datagram
            }
        }
        self.blocked = false;
        Ok(true)
    }

    fn send_plain(&mut self, t: &Tx, p: *const u8) -> bool {
        let (sa, l) = from_addr(&t.to);
        let mut off = 0;
        while off < t.len {
            let n = t.seg.min(t.len - off);
            let r = unsafe {
                libc::sendto(self.conf.fd, p.add(off as usize).cast(), n as usize, 0, (&raw const sa).cast(), l)
            };
            self.st.tx_calls += 1;
            if r < 0 {
                match errno() {
                    libc::EINTR => continue,
                    // The start of the train may go twice: harmless in QUIC.
                    libc::EAGAIN | libc::ENOBUFS => return false,
                    _ => (),
                }
            } else {
                self.st.tx_dgrams += 1;
            }
            off += n;
        }
        true
    }

    fn block(&mut self) {
        self.st.tx_blocked += 1;
        self.blocked = true;
    }

    fn receive(&mut self) -> Result<usize, String> {
        let g = self.guest.as_mut().ok_or("no instance")?;
        let bufs = g.ctl()?.rx_buf;
        for (i, b) in bufs.iter().enumerate() {
            self.iov[i] = libc::iovec { iov_base: g.bytes(*b, RXBUF)?.cast(), iov_len: RXBUF };
            let h = &mut self.hdr[i].msg_hdr;
            h.msg_iov = &raw mut self.iov[i];
            h.msg_iovlen = 1;
            h.msg_name = (&raw mut self.from[i]).cast();
            h.msg_namelen = size_of::<libc::sockaddr_in6>() as u32;
            h.msg_control = (&raw mut self.ctl[i]).cast();
            h.msg_controllen = size_of::<Cmsg>();
            h.msg_flags = 0;
        }
        let n = loop {
            let n = unsafe { libc::recvmmsg(self.conf.fd, self.hdr.as_mut_ptr(), RXV as u32, 0, null_mut()) };
            if n >= 0 || errno() != libc::EINTR {
                break n;
            }
        };
        if n <= 0 {
            return Ok(0);
        }
        self.st.rx_calls += 1;
        let c = g.ctl()?;
        for i in 0..n as usize {
            let h = &self.hdr[i];
            let len = if h.msg_hdr.msg_flags & libc::MSG_TRUNC != 0 { 0 } else { h.msg_len };
            let mut seg = len;
            unsafe {
                let cm = libc::CMSG_FIRSTHDR(&h.msg_hdr);
                if !cm.is_null() && (*cm).cmsg_level == libc::SOL_UDP && (*cm).cmsg_type == libc::UDP_GRO {
                    let v = (libc::CMSG_DATA(cm) as *const c_int).read_unaligned();
                    if v > 0 {
                        seg = v as u32;
                    }
                }
            }
            c.rx[i] = RxMsg { from: to_addr(&self.from[i]), len, seg };
            if len > 0 {
                self.st.rx_dgrams += u64::from(len.div_ceil(seg));
            }
        }
        Ok(n as usize)
    }

    /// Calls the core for the queued answers and connections until nothing is
    /// left to send.
    fn drain(&mut self) -> Result<(), String> {
        loop {
            if self.blocked {
                return Ok(());
            }
            if self.resp.is_empty() && !self.want_tx && !self.more {
                return Ok(());
            }
            let reqs = self.call(F_FORCE_TX, 0)?;
            debug_assert!(reqs.is_empty());
            self.send()?;
        }
    }
}

/// Hands the requests to the host.  It may call respond() at once, so there
/// must be no reference to *srv here.
unsafe fn dispatch(srv: *mut Srv, reqs: Vec<Req>) {
    for q in reqs {
        unsafe {
            let r = Box::into_raw(Box::new(LabReq {
                size: q.size.min(BODY_MAX) as usize,
                t0: now(),
                stream: q.token as usize as *mut c_void,
                dead: 0,
                host: HostPriv([0; 160]),
            }));
            (*srv).live.insert(r);
            (*srv).st.reqs += 1;
            let (f, a) = ((*srv).conf.on_request, (*srv).conf.arg);
            f(a, r);
        }
    }
}

/// Runs `f`, dispatches its requests, sends; a failed guest is replaced.
unsafe fn step(srv: *mut Srv, f: impl FnOnce(&mut Srv) -> Result<Vec<Req>, String>) -> bool {
    unsafe {
        let r = f(&mut *srv).and_then(|reqs| {
            dispatch(srv, reqs);
            let s = &mut *srv;
            if !s.blocked {
                s.send()?;
            }
            s.drain()
        });
        if let Err(e) = r {
            (*srv).restart(&e);
            return false;
        }
        true
    }
}

unsafe extern "C" fn create(conf: *const LabConf) -> *mut Srv {
    let conf = unsafe { *conf };
    let file = |p: *const c_char| {
        let n = unsafe { std::ffi::CStr::from_ptr(p) }.to_string_lossy().into_owned();
        std::fs::read(&n).map_err(|e| format!("{n}: {e}"))
    };
    let make = || -> Result<Box<Srv>, String> {
        let mut reset_key = [0u8; 32];
        if unsafe { libc::getrandom(reset_key.as_mut_ptr().cast(), 32, 0) } != 32 {
            return Err(String::from("getrandom"));
        }
        let factory = side::Factory::new(Opts {
            cert: file(conf.cert)?,
            key: file(conf.key)?,
            gso: conf.gso != 0,
            traps: envi("LAB_TRAP", 0) != 0,
            idle_ms: envi("LAB_IDLE_MS", 30000),
            reset_key,
        })?;
        let guest = factory.start(now())?;
        if conf.gro != 0 {
            let on: c_int = 1;
            unsafe { libc::setsockopt(conf.fd, libc::SOL_UDP, libc::UDP_GRO, (&raw const on).cast(), 4) };
        }
        Ok(Box::new(Srv {
            conf,
            st: LabStats::default(),
            factory,
            guest: Some(guest),
            gso: conf.gso != 0,
            live: HashSet::new(),
            resp: Vec::new(),
            tx: Vec::new(),
            tx_pos: 0,
            blocked: false,
            more: false,
            want_tx: false,
            deadline: u64::MAX,
            conns_base: 0,
            restarts: 0,
            past: [0; 5],
            hdr: Box::new(unsafe { zeroed() }),
            iov: Box::new(unsafe { zeroed() }),
            from: Box::new(unsafe { zeroed() }),
            ctl: Box::new([const { Cmsg([0; TX_CMSG]) }; RXV]),
        }))
    };
    match make() {
        Ok(s) => Box::into_raw(s),
        Err(e) => {
            eprintln!("{e}");
            null_mut()
        }
    }
}

unsafe extern "C" fn readable(srv: *mut Srv) -> c_int {
    unsafe {
        for _ in 0..(*srv).conf.rx_budget.max(1) {
            let mut n = 0;
            let ok = step(srv, |s| {
                n = s.receive()?;
                if n == 0 { Ok(Vec::new()) } else { s.call(0, n) }
            });
            if ok && n < RXV {
                return 0;
            }
            if (*srv).guest.is_none() {
                return 0;
            }
        }
        1
    }
}

unsafe extern "C" fn writable(srv: *mut Srv) {
    unsafe {
        step(srv, |s| s.send().map(|_| Vec::new()));
    }
}

unsafe extern "C" fn want_write(srv: *mut Srv) -> c_int {
    c_int::from(unsafe { (*srv).blocked })
}

unsafe extern "C" fn deadline(srv: *mut Srv) -> u64 {
    unsafe { (*srv).deadline }
}

unsafe extern "C" fn timer(srv: *mut Srv) {
    unsafe {
        let t = now();
        let s = &mut *srv;
        if s.deadline > t {
            return;
        }
        if s.guest.is_none() {
            return s.start();
        }
        let late = t - s.deadline;
        s.st.timers += 1;
        s.st.late_ns += late;
        s.st.late_max = s.st.late_max.max(late);
        step(srv, |s| s.call(0, 0));
    }
}

unsafe extern "C" fn respond(srv: *mut Srv, req: *mut LabReq, status: c_int) {
    unsafe {
        let r = Box::from_raw(req);
        if r.dead != 0 {
            return;
        }
        (*srv).live.remove(&req);
        (*srv).resp.push(Resp {
            token: r.stream as usize as u64,
            size: (r.size as u64).min(BODY_MAX),
            status: status as u32,
            ..Default::default()
        });
    }
}

unsafe extern "C" fn flush(srv: *mut Srv) {
    unsafe {
        step(srv, |_| Ok(Vec::new()));
    }
}

unsafe extern "C" fn stats(srv: *mut Srv) -> *mut LabStats {
    unsafe { &raw mut (*srv).st }
}

unsafe extern "C" fn destroy(srv: *mut Srv) {
    if srv.is_null() {
        return;
    }
    unsafe {
        let mut s = Box::from_raw(srv);
        let mut n = s.past;
        if let Some(g) = &mut s.guest {
            for (a, b) in n.iter_mut().zip(g.crossings()) {
                *a += b;
            }
            if g.close(now()).is_ok() && s.call(F_FORCE_TX, 0).is_ok() {
                let _ = s.send();
            }
        }
        let r = s.st.reqs.max(1) as f64;
        let imports: u64 = n[1..].iter().sum();
        eprintln!(
            "{{\"crossings\":{{\"guest_calls\":{},\"imports\":{},\"open_batch\":{},\"key_ops\":{},\"body\":{},\"other\":{}}},\
             \"per_request\":{{\"guest_calls\":{:.3},\"imports\":{:.3}}},\"restarts\":{}}}",
            n[0], imports, n[1], n[2], n[3], n[4], n[0] as f64 / r, imports as f64 / r, s.restarts
        );
        for r in s.live.drain() {
            drop(Box::from_raw(r));
        }
    }
}
