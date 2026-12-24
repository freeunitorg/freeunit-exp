//! The core in a Wasmtime sandbox (a plain core module: the arguments are
//! integers and addresses, and both sides read the same linear memory.  The
//! canonical ABI of components would copy every list and byte string.)
//!
//! The guest gets the imports of module "lab" and a few functions of WASI
//! preview 1 (clock, random numbers, stderr).  It has no files, no sockets and
//! no environment.

use h3core::abi::*;
use rustls::quic::{HeaderProtectionKey, KeyChange, Keys, PacketKey, Secrets, ServerConnection, Suite};
use std::sync::Arc;
use std::time::Duration;
use wasmtime::{
    Caller, Config, Engine, Extern, InstancePre, Linker, Memory, Module, Store, StoreLimits, StoreLimitsBuilder, Trap,
    TypedFunc,
};

type Error = wasmtime::Error;

unsafe extern "C" {
    static lab_guest_start: u8;
    static lab_guest_end: u8;
}

/// What a handle of the guest stands for.
enum Obj {
    Free,
    Hp { k: Box<dyn HeaderProtectionKey>, largest: u64 },
    Pk(Box<dyn PacketKey>),
    Hs { c: Box<ServerConnection>, next: Option<Secrets> },
}

pub struct State {
    limits: StoreLimits,
    mem: Option<Memory>,
    tls: Arc<rustls::ServerConfig>,
    initial: Suite,
    objs: Vec<Obj>, // [0] is never used
    free: Vec<u32>,
    // guest calls, open_batch, key operations, body, other imports
    n: [u64; 5],
}

fn bad(what: &str) -> Error {
    Error::msg(format!("guest error: {what}"))
}

impl State {
    fn put(&mut self, o: Obj) -> u32 {
        if let Some(i) = self.free.pop() {
            self.objs[i as usize] = o;
            return i;
        }
        self.objs.push(o);
        self.objs.len() as u32 - 1
    }
    fn hp(&mut self, h: u32) -> Result<(&dyn HeaderProtectionKey, &mut u64), Error> {
        match self.objs.get_mut(h as usize) {
            Some(Obj::Hp { k, largest }) => Ok((&**k, largest)),
            _ => Err(bad("not a header key")),
        }
    }
    fn pk(&self, h: u32) -> Result<&dyn PacketKey, Error> {
        match self.objs.get(h as usize) {
            Some(Obj::Pk(k)) => Ok(&**k),
            _ => Err(bad("not a packet key")),
        }
    }
    fn hs(&mut self, h: u32) -> Result<(&mut ServerConnection, &mut Option<Secrets>), Error> {
        match self.objs.get_mut(h as usize) {
            Some(Obj::Hs { c, next }) => Ok((c, next)),
            _ => Err(bad("not a handshake")),
        }
    }
    fn drop_obj(&mut self, h: u32) -> Result<(), Error> {
        match self.objs.get_mut(h as usize) {
            Some(o) if !matches!(o, Obj::Free) => {
                *o = Obj::Free;
                self.free.push(h);
                Ok(())
            }
            _ => Err(bad("freed twice")),
        }
    }
    fn keys(&mut self, k: Keys, kind: u32) -> KeyRes {
        KeyRes {
            conf_limit: k.local.packet.confidentiality_limit(),
            integ_limit: k.remote.packet.integrity_limit(),
            hp_local: self.put(Obj::Hp { k: k.local.header, largest: 0 }),
            hp_remote: self.put(Obj::Hp { k: k.remote.header, largest: 0 }),
            pk_local: self.put(Obj::Pk(k.local.packet)),
            pk_remote: self.put(Obj::Pk(k.remote.packet)),
            kind,
            flags: 0,
        }
    }
}

fn split<'a>(c: &'a mut Caller<'_, State>) -> (&'a mut [u8], &'a mut State) {
    let m = c.data().mem.unwrap();
    m.data_and_store_mut(c)
}

fn part(m: &mut [u8], p: u32, len: u32) -> Result<&mut [u8], Error> {
    let p = p as usize;
    m.get_mut(p..p + len as usize).ok_or_else(|| bad("address outside of the memory"))
}

/// Plain integers only (abi.rs), every bit pattern is a value.
fn put<T: Copy>(m: &mut [u8], p: u32, v: &T) -> Result<(), Error> {
    let b = part(m, p, size_of::<T>() as u32)?;
    unsafe { (b.as_mut_ptr() as *mut T).write_unaligned(*v) };
    Ok(())
}

fn hp_apply(k: &dyn HeaderProtectionKey, pkt: &mut [u8], pn_off: usize, enc: bool) -> Result<(), Error> {
    if pn_off < 1 || pkt.len() < pn_off + 4 + k.sample_len() {
        return Err(bad("packet too short"));
    }
    let (s, f, pn) = h3core::tls::hp_split(pkt, pn_off, k.sample_len());
    let r = if enc { k.encrypt_in_place(s, f, pn) } else { k.decrypt_in_place(s, f, pn) };
    r.map_err(|_| bad("header protection"))
}

/// RFC 9000, A.3.
fn decode_pn(largest: u64, truncated: u64, bits: u32) -> u64 {
    let expected = largest + 1;
    let win = 1u64 << bits;
    let c = (expected & !(win - 1)) | truncated;
    if c + win / 2 <= expected && c < (1 << 62) - win {
        c + win
    } else if c > expected + win / 2 && c >= win {
        c - win
    } else {
        c
    }
}

fn open_one(m: &mut [u8], s: &mut State, o: &mut Open) -> Result<(), Error> {
    let pkt = part(m, u32::try_from(o.addr).map_err(|_| bad("address"))?, o.len)?;
    let off = o.pn_off as usize;
    let (k, last) = s.hp(o.hp)?;
    hp_apply(k, pkt, off, false)?;
    let n = (pkt[0] & 3) as usize + 1;
    if u32::from(pkt[0] >> 2 & 1) != o.phase {
        o.status = O_HEADER;
        return Ok(());
    }
    let t = pkt[off..off + n].iter().fold(0, |a, b| a << 8 | u64::from(*b));
    let largest = (*last).max(o.largest).min(1 << 62);
    let pn = decode_pn(largest, t, n as u32 * 8);
    let (h, p) = pkt.split_at_mut(off + n);
    if s.pk(o.pk)?.decrypt_in_place(pn, h, p).is_ok() {
        o.pn = pn;
        o.status = O_OK;
        let last = s.hp(o.hp)?.1;
        *last = (*last).max(pn);
    } else {
        o.status = O_FAIL;
    }
    Ok(())
}

fn imports(l: &mut Linker<State>) -> Result<(), Error> {
    l.func_wrap("lab", "body_read", |mut c: Caller<'_, State>, dst: u32, off: u64, len: u32| {
        c.data_mut().n[3] += 1;
        let (m, _) = split(&mut c);
        let d = part(m, dst, len)?;
        if off > BODY_MAX || off + u64::from(len) > BODY_MAX {
            return Err(bad("body offset"));
        }
        unsafe { d.as_mut_ptr().copy_from_nonoverlapping(crate::lab_body.add(off as usize), len as usize) };
        Ok(())
    })?;
    l.func_wrap("lab", "open_batch", |mut c: Caller<'_, State>, p: u32, n: u32| {
        c.data_mut().n[1] += 1;
        let (m, s) = split(&mut c);
        const SZ: u32 = size_of::<Open>() as u32;
        if n > 1 << 16 {
            return Err(bad("batch too long"));
        }
        for i in 0..n {
            let at = p.checked_add(i * SZ).ok_or_else(|| bad("address"))?;
            let mut o = unsafe { (part(m, at, SZ)?.as_ptr() as *const Open).read_unaligned() };
            open_one(m, s, &mut o)?;
            put(m, at, &o)?;
        }
        Ok(())
    })?;
    l.func_wrap(
        "lab",
        "open",
        |mut c: Caller<'_, State>, pk: u32, pn: u64, h: u32, hl: u32, p: u32, pl: u32| -> Result<u32, Error> {
            c.data_mut().n[2] += 1;
            let (m, s) = split(&mut c);
            let hdr = part(m, h, hl)?.to_vec();
            let k = s.pk(pk)?;
            if (pl as usize) < k.tag_len() {
                return Ok(0);
            }
            Ok(u32::from(k.decrypt_in_place(pn, &hdr, part(m, p, pl)?).is_ok()))
        },
    )?;
    l.func_wrap("lab", "hp_apply", |mut c: Caller<'_, State>, hp: u32, p: u32, len: u32, off: u32, enc: u32| {
        c.data_mut().n[2] += 1;
        let (m, s) = split(&mut c);
        hp_apply(s.hp(hp)?.0, part(m, p, len)?, off as usize, enc != 0)
    })?;
    l.func_wrap(
        "lab",
        "initial_keys",
        |mut c: Caller<'_, State>, v: u32, cid: u32, len: u32, res: u32| -> Result<u32, Error> {
            c.data_mut().n[2] += 1;
            let (m, s) = split(&mut c);
            let Some(v) = h3core::tls::version(v) else { return Ok(0) };
            let k = s.initial.keys(part(m, cid, len.min(20))?, rustls::Side::Server, v);
            let r = s.keys(k, 1);
            put(m, res, &r)?;
            Ok(1)
        },
    )?;
    l.func_wrap("lab", "hs_new", |mut c: Caller<'_, State>, v: u32, p: u32, len: u32| -> Result<u32, Error> {
        c.data_mut().n[2] += 1;
        let (m, s) = split(&mut c);
        let v = h3core::tls::version(v).ok_or_else(|| bad("version"))?;
        let p = part(m, p, len.min(4096))?.to_vec();
        let h = ServerConnection::new(s.tls.clone(), v, p).map_err(|e| Error::msg(e.to_string()))?;
        Ok(s.put(Obj::Hs { c: Box::new(h), next: None }))
    })?;
    l.func_wrap("lab", "hs_read", |mut c: Caller<'_, State>, h: u32, p: u32, len: u32| -> Result<u32, Error> {
        c.data_mut().n[2] += 1;
        let (m, s) = split(&mut c);
        let (t, _) = s.hs(h)?;
        #[allow(deprecated)]
        let r = t.read_hs(part(m, p, len)?);
        if r.is_err() {
            return Ok(H_ERROR | t.alert().map_or(0, |a| u32::from(u8::from(a))) << 8);
        }
        Ok(if t.alpn_protocol().is_some() { H_DATA_READY } else { 0 }
            | if t.is_handshaking() { H_HANDSHAKING } else { 0 })
    })?;
    l.func_wrap(
        "lab",
        "hs_write",
        |mut c: Caller<'_, State>, h: u32, p: u32, cap: u32, res: u32| -> Result<u32, Error> {
            c.data_mut().n[2] += 1;
            let (m, s) = split(&mut c);
            let mut out = Vec::new();
            let (t, next) = s.hs(h)?;
            let k = t.write_hs(&mut out);
            let flags = if t.is_handshaking() { H_HANDSHAKING } else { 0 };
            let mut r = match k {
                None => KeyRes::default(),
                Some(KeyChange::Handshake { keys }) => s.keys(keys, 1),
                Some(KeyChange::OneRtt { keys, next: n }) => {
                    *next = Some(n);
                    s.keys(keys, 2)
                }
            };
            r.flags = flags;
            put(m, res, &r)?;
            if out.len() > cap as usize {
                return Err(Error::msg("the certificate chain is longer than the guest's buffer"));
            }
            part(m, p, out.len() as u32)?.copy_from_slice(&out);
            Ok(out.len() as u32)
        },
    )?;
    l.func_wrap("lab", "hs_params", |mut c: Caller<'_, State>, h: u32, p: u32, cap: u32| -> Result<i32, Error> {
        c.data_mut().n[2] += 1;
        let (m, s) = split(&mut c);
        let (t, _) = s.hs(h)?;
        match t.quic_transport_parameters() {
            Some(b) if b.len() <= cap as usize => {
                part(m, p, b.len() as u32)?.copy_from_slice(b);
                Ok(b.len() as i32)
            }
            Some(_) => Ok(0), // too long: the guest finds that parameters are missing
            None => Ok(-1),
        }
    })?;
    l.func_wrap("lab", "hs_next_keys", |mut c: Caller<'_, State>, h: u32, res: u32| -> Result<(), Error> {
        c.data_mut().n[2] += 1;
        let (m, s) = split(&mut c);
        let (_, next) = s.hs(h)?;
        let mut r = KeyRes::default();
        if let Some(n) = next {
            let k = n.next_packet_keys();
            r.kind = 2;
            r.conf_limit = k.local.confidentiality_limit();
            r.integ_limit = k.remote.integrity_limit();
            r.pk_local = s.put(Obj::Pk(k.local));
            r.pk_remote = s.put(Obj::Pk(k.remote));
        }
        put(m, res, &r)
    })?;
    wasi(l)
}

/// The part of WASI preview 1 that the Rust library needs.
fn wasi(l: &mut Linker<State>) -> Result<(), Error> {
    const W: &str = "wasi_snapshot_preview1";
    l.func_wrap(W, "clock_time_get", |mut c: Caller<'_, State>, id: i32, _: i64, p: u32| -> Result<i32, Error> {
        c.data_mut().n[4] += 1;
        let mut t = unsafe { std::mem::zeroed::<libc::timespec>() };
        unsafe { libc::clock_gettime(if id == 0 { libc::CLOCK_REALTIME } else { libc::CLOCK_MONOTONIC }, &mut t) };
        put(split(&mut c).0, p, &(t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64))?;
        Ok(0)
    })?;
    l.func_wrap(W, "random_get", |mut c: Caller<'_, State>, p: u32, len: u32| -> Result<i32, Error> {
        c.data_mut().n[4] += 1;
        let b = part(split(&mut c).0, p, len)?;
        for x in b.chunks_mut(256) {
            if unsafe { libc::getrandom(x.as_mut_ptr().cast(), x.len(), 0) } != x.len() as isize {
                return Err(Error::msg("getrandom"));
            }
        }
        Ok(0)
    })?;
    l.func_wrap(W, "fd_write", |mut c: Caller<'_, State>, fd: i32, iov: u32, n: u32, out: u32| -> Result<i32, Error> {
        // The panic message of the guest, cut to something sane.
        let (m, _) = split(&mut c);
        let mut total = 0u32;
        for i in 0..n.min(16) {
            let at = iov.checked_add(i * 8).ok_or_else(|| bad("address"))?;
            let v = part(m, at, 8)?;
            let p = u32::from_le_bytes(v[..4].try_into().unwrap());
            let len = u32::from_le_bytes(v[4..].try_into().unwrap());
            let b = part(m, p, len)?;
            if fd == 2 {
                eprint!("{}", String::from_utf8_lossy(&b[..b.len().min(512)]));
            }
            total = total.wrapping_add(len);
        }
        put(m, out, &total)?;
        Ok(0)
    })?;
    l.func_wrap(W, "environ_sizes_get", |mut c: Caller<'_, State>, a: u32, b: u32| -> Result<i32, Error> {
        let (m, _) = split(&mut c);
        put(m, a, &0u32)?;
        put(m, b, &0u32)?;
        Ok(0)
    })?;
    l.func_wrap(W, "environ_get", |_: i32, _: i32| -> i32 { 0 })?;
    l.func_wrap(W, "sched_yield", || -> i32 { 0 })?;
    l.func_wrap(W, "proc_exit", |code: i32| -> Result<(), Error> { Err(Error::msg(format!("exit({code})"))) })?;
    Ok(())
}

pub struct Factory {
    engine: Engine,
    pre: InstancePre<State>,
    tls: Arc<rustls::ServerConfig>,
    initial: Suite,
    o: crate::Opts,
    mem_max: usize,
    epoch: bool,
}

pub struct Guest {
    store: Store<State>,
    mem: Memory,
    ctl: usize,
    run: TypedFunc<(u32, u64, u32, u32), ()>,
    close: TypedFunc<u64, ()>,
    epoch: bool,
}

fn text(e: Error) -> String {
    // Trap code first, the backtrace of the guest after it.
    match e.downcast_ref::<Trap>() {
        Some(t) => format!("{t}"),
        None => format!("{e:#}"),
    }
}

impl Factory {
    pub fn new(o: crate::Opts) -> Result<Factory, String> {
        Self::make(o).map_err(|e| format!("{e:?}"))
    }

    fn make(o: crate::Opts) -> Result<Factory, Error> {
        let epoch = crate::envi("LAB_EPOCH", 0) != 0;
        let mut c = Config::new();
        c.epoch_interruption(epoch);
        if crate::envi("LAB_PERFMAP", 0) != 0 {
            c.profiler(wasmtime::ProfilingStrategy::PerfMap);
        }
        let engine = Engine::new(&c)?;

        let t0 = std::time::Instant::now();
        // LAB_CWASM: a file from the first start, so that the next start does
        // not compile.  It is machine code: trust it like a shared library.
        let cache = std::env::var_os("LAB_CWASM");
        let module = match &cache {
            Some(f) if std::path::Path::new(f).exists() => unsafe { Module::deserialize_file(&engine, f)? },
            _ => {
                let (a, b) = (&raw const lab_guest_start, &raw const lab_guest_end);
                let code = unsafe { std::slice::from_raw_parts(a, b.offset_from(a) as usize) };
                Module::new(&engine, code)?
            }
        };
        if let Some(f) = &cache
            && !std::path::Path::new(f).exists()
        {
            let _ = std::fs::write(f, module.serialize()?);
        }
        eprintln!("guest module ready in {:.0} ms", t0.elapsed().as_secs_f64() * 1e3);

        let mut l = Linker::new(&engine);
        imports(&mut l)?;
        let pre = l.instantiate_pre(&module)?;

        let p = crate::crypto_provider();
        let (tls, initial) = h3core::tls::server_config(p, &o.cert, &o.key, false).map_err(Error::msg)?;

        if epoch {
            let e = engine.weak();
            std::thread::spawn(move || {
                while let Some(e) = e.upgrade() {
                    e.increment_epoch();
                    drop(e);
                    std::thread::sleep(Duration::from_millis(10));
                }
            });
        }
        let mem_max = crate::envi("LAB_WASM_MB", 512) as usize * (1 << 20);
        Ok(Factory { engine, pre, tls, initial, o, mem_max, epoch })
    }

    pub fn start(&self, now: u64) -> Result<Guest, String> {
        self.instance(now).map_err(|e| format!("{e:?}"))
    }

    fn instance(&self, now: u64) -> Result<Guest, Error> {
        let limits = StoreLimitsBuilder::new().memory_size(self.mem_max).instances(1).memories(1).tables(1).build();
        let state = State {
            limits,
            mem: None,
            tls: self.tls.clone(),
            initial: self.initial,
            objs: vec![Obj::Free],
            free: Vec::new(),
            n: [0; 5],
        };
        let mut store = Store::new(&self.engine, state);
        store.limiter(|s| &mut s.limits);
        if self.epoch {
            store.set_epoch_deadline(100);
        }
        let i = self.pre.instantiate(&mut store)?;
        let Some(Extern::Memory(mem)) = i.get_export(&mut store, "memory") else { return Err(bad("no memory")) };
        store.data_mut().mem = Some(mem);
        if let Ok(f) = i.get_typed_func::<(), ()>(&mut store, "_initialize") {
            f.call(&mut store, ())?;
        }

        let alloc = i.get_typed_func::<u32, u32>(&mut store, "lab_alloc")?;
        // The guest gets the key file only if it does TLS itself.
        let own_tls = !self.pre.module().imports().any(|x| x.name() == "hs_new");
        let empty = Vec::new();
        let (cert, key) = if own_tls { (&self.o.cert, &self.o.key) } else { (&empty, &empty) };
        let mut at = [0u32; 3];
        for (a, b) in at.iter_mut().zip([&self.o.reset_key[..], cert, key]) {
            *a = alloc.call(&mut store, b.len() as u32)?;
            mem.write(&mut store, *a as usize, b)?;
        }
        let init = i.get_typed_func::<(u64, u32, u32, u32, u32, u32, u32, u32, u32), u32>(&mut store, "lab_init")?;
        let mut flags = 0;
        if self.o.traps {
            flags |= I_TRAPS;
        }
        if crate::envi("LAB_CHACHA", 1) != 0 {
            flags |= I_CHACHA;
        }
        let ctl = init.call(
            &mut store,
            (now, flags, self.o.gso.into(), self.o.idle_ms, at[0], at[1], cert.len() as u32, at[2], key.len() as u32),
        )? as usize;
        if ctl == 0 || ctl % align_of::<Ctl>() != 0 {
            return Err(bad("lab_init failed"));
        }
        let run = i.get_typed_func(&mut store, "lab_run")?;
        let close = i.get_typed_func(&mut store, "lab_close")?;
        Ok(Guest { store, mem, ctl, run, close, epoch: self.epoch })
    }
}

impl Guest {
    pub fn ctl(&mut self) -> Result<&mut Ctl, String> {
        let p = self.bytes(self.ctl as u64, size_of::<Ctl>())?;
        Ok(unsafe { &mut *(p as *mut Ctl) })
    }

    /// The one place where an address of the guest becomes a pointer.
    pub fn bytes(&mut self, addr: u64, len: usize) -> Result<*mut u8, String> {
        let m = self.mem.data_mut(&mut self.store);
        let a = usize::try_from(addr).map_err(|_| "address")?;
        match a.checked_add(len).and_then(|e| m.get_mut(a..e)) {
            Some(b) => Ok(b.as_mut_ptr()),
            None => Err(String::from("the guest gave an address outside of its memory")),
        }
    }

    pub fn run(&mut self, flags: u32, now: u64, n_rx: usize, n_resp: usize) -> Result<(), String> {
        self.store.data_mut().n[0] += 1;
        if self.epoch {
            self.store.set_epoch_deadline(10); // 100 ms
        }
        self.run.call(&mut self.store, (flags, now, n_rx as u32, n_resp as u32)).map_err(text)
    }

    pub fn close(&mut self, now: u64) -> Result<(), String> {
        if self.epoch {
            self.store.set_epoch_deadline(10);
        }
        self.close.call(&mut self.store, now).map_err(text)
    }

    /// Packet protection of everything that lab_run() has built, then the keys
    /// that the guest has dropped.
    pub fn seal(&mut self) -> Result<(), String> {
        self.seal_all().map_err(text)
    }

    fn seal_all(&mut self) -> Result<(), Error> {
        let c = self.ctl().map_err(Error::msg)?;
        let (seals, frees) = (c.seals, c.frees);
        let (m, s) = self.mem.data_and_store_mut(&mut self.store);
        let addr = |l: &List, i: u64, sz: usize| {
            l.addr.checked_add(i * sz as u64).and_then(|a| u32::try_from(a).ok()).ok_or_else(|| bad("address"))
        };
        if seals.n > 1 << 20 || frees.n > 1 << 24 {
            return Err(bad("list too long"));
        }
        for i in 0..seals.n {
            let b = part(m, addr(&seals, i, size_of::<Seal>())?, size_of::<Seal>() as u32)?;
            let x = unsafe { (b.as_ptr() as *const Seal).read_unaligned() };
            let pkt = part(m, u32::try_from(x.addr).map_err(|_| bad("address"))?, x.len)?;
            let k = s.pk(x.pk)?;
            let end = pkt.len().checked_sub(k.tag_len()).filter(|e| *e >= x.hdr as usize).ok_or_else(|| bad("seal"))?;
            let (h, rest) = pkt.split_at_mut(x.hdr as usize);
            let (p, t) = rest.split_at_mut(end - x.hdr as usize);
            let tag = k.encrypt_in_place(x.pn, h, p).map_err(|_| bad("seal"))?;
            t.copy_from_slice(tag.as_ref());
            hp_apply(s.hp(x.hp)?.0, pkt, x.pn_off as usize, true)?;
        }
        for i in 0..frees.n {
            let b = part(m, addr(&frees, i, 4)?, 4)?;
            let h = u32::from_le_bytes(b.try_into().unwrap());
            s.drop_obj(h)?;
        }
        Ok(())
    }

    pub fn crossings(&self) -> [u64; 5] {
        self.store.data().n
    }
}
