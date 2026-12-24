//! TLS and packet protection on the host; the guest holds handles.
//!
//! Sending: PacketKey::encrypt() and HeaderKey::encrypt() only note what is to
//! do.  The host seals the whole list after lab_run() has returned, so sealing
//! costs no border crossing.
//!
//! Receiving: quinn wants the plaintext at once.  Before it sees a batch, one
//! call of open_batch() opens all short-header packets of known connections in
//! place; HeaderKey::decrypt() and PacketKey::decrypt() then only look up the
//! result.  Handshake packets and packets around a key update go one by one.
//! That is sound because the host does the same as quinn would (RFC 9001 5.4,
//! RFC 9000 A.3): a packet opened with a wrong guess fails and is lost.

use bytes::{Bytes, BytesMut};
use h3core::abi::*;
use h3core::{Env, list_of};
use quinn_proto::crypto::{self, CryptoError, ExportKeyingMaterialError, HeaderKey, KeyPair, Keys, PacketKey, UnsupportedVersion};
use quinn_proto::transport_parameters::TransportParameters;
use quinn_proto::{ConnectionId, Side, TransportError, TransportErrorCode};
use std::any::Any;
use std::sync::Arc;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering::Relaxed};

#[link(wasm_import_module = "lab")]
unsafe extern "C" {
    fn initial_keys(version: u32, cid: *const u8, len: usize, res: *mut KeyRes) -> u32;
    fn hs_new(version: u32, params: *const u8, len: usize) -> u32;
    /// Returns H_*.
    fn hs_read(h: u32, p: *const u8, len: usize) -> u32;
    fn hs_write(h: u32, p: *mut u8, cap: usize, res: *mut KeyRes) -> usize;
    /// Transport parameters of the peer: length, or -1 if not there yet.
    fn hs_params(h: u32, p: *mut u8, cap: usize) -> i32;
    fn hs_next_keys(h: u32, res: *mut KeyRes);
    fn hp_apply(hp: u32, p: *mut u8, len: usize, pn_off: usize, encrypt: u32);
    fn open(pk: u32, pn: u64, hdr: *const u8, hdr_len: usize, p: *mut u8, len: usize) -> u32;
    fn open_batch(p: *mut Open, n: usize);
}

static mut SEALS: Vec<Seal> = Vec::new();
static mut FREES: Vec<u32> = Vec::new();
static mut PRE: Vec<Open> = Vec::new();
static mut PRE_MAP: Vec<u32> = Vec::new(); // event -> index in PRE, or MAX
static mut CUR: Option<usize> = None;
static mut LAST: Option<Arc<RxState>> = None;

/// What the guest must know to let the host open packets ahead of quinn.
#[derive(Default)]
struct RxState {
    hp: AtomicU32,
    pk: AtomicU32, // current receive key, 0: no 1-RTT keys yet
    gen_: AtomicU32, // its key update generation; the phase bit is gen & 1
    largest: AtomicU64,
}

pub unsafe fn begin() {
    unsafe {
        SEALS.clear();
        FREES.clear();
    }
}

pub unsafe fn publish(ctl: &mut Ctl) {
    unsafe {
        ctl.seals = list_of(&SEALS);
        ctl.frees = list_of(&FREES);
    }
}

pub struct Guest(Arc<Server>);

impl Guest {
    pub fn new(_cert: &[u8], _key: &[u8], _flags: u32) -> Result<Guest, ()> {
        Ok(Guest(Arc::new(Server)))
    }
}

impl Env for Guest {
    type Tag = Arc<RxStatePub>;

    fn server_crypto(&self) -> Arc<dyn crypto::ServerConfig> {
        self.0.clone()
    }
    fn tag(&mut self) -> Self::Tag {
        Arc::new(RxStatePub(unsafe { LAST.take() }.unwrap_or_default()))
    }
    fn pre_add(&mut self, tag: &Self::Tag, d: &[u8]) {
        let t = &tag.0;
        unsafe {
            let pk = t.pk.load(Relaxed);
            // Short header, our 8-byte CID, room for the sample.
            if d[0] & 0x80 != 0 || pk == 0 || d.len() < 1 + CID + 4 + 16 {
                PRE_MAP.push(u32::MAX);
                return;
            }
            PRE_MAP.push(PRE.len() as u32);
            PRE.push(Open {
                addr: d.as_ptr() as usize as u64,
                largest: t.largest.load(Relaxed),
                pn: 0,
                len: d.len() as u32,
                pn_off: 1 + CID as u32,
                hp: t.hp.load(Relaxed),
                pk,
                phase: t.gen_.load(Relaxed) & 1,
                status: O_NONE,
            });
        }
    }
    fn pre_run(&mut self) {
        unsafe {
            if !PRE.is_empty() {
                open_batch(PRE.as_mut_ptr(), PRE.len());
            }
        }
    }
    fn pre_select(&mut self, i: usize) {
        unsafe {
            CUR = PRE_MAP.get(i).filter(|k| **k != u32::MAX).map(|k| *k as usize);
        }
    }
    fn pre_end(&mut self) {
        unsafe {
            CUR = None;
            PRE.clear();
            PRE_MAP.clear();
        }
    }
    fn body(&self, off: usize, len: usize) -> Bytes {
        crate::body(off, len)
    }
    fn crash(&self, how: &[u8]) {
        crate::crash(how)
    }
}

pub struct RxStatePub(Arc<RxState>);

const CID: usize = 8;

fn current(p: *const u8) -> Option<&'static Open> {
    unsafe { CUR.and_then(|i| PRE.get(i)).filter(|o| o.addr == p as usize as u64) }
}

struct Handle(u32);

impl Drop for Handle {
    fn drop(&mut self) {
        unsafe { FREES.push(self.0) }
    }
}

struct Hp(Handle);

impl HeaderKey for Hp {
    fn decrypt(&self, pn_off: usize, packet: &mut [u8]) {
        if current(packet.as_ptr()).is_some_and(|o| o.status != O_NONE) {
            return; // the host has done it
        }
        unsafe { hp_apply(self.0.0, packet.as_mut_ptr(), packet.len(), pn_off, 0) }
    }
    fn encrypt(&self, pn_off: usize, packet: &mut [u8]) {
        unsafe {
            if let Some(s) = SEALS.last_mut()
                && s.addr == packet.as_ptr() as usize as u64
                && s.hp == 0
            {
                s.hp = self.0.0;
                s.pn_off = pn_off as u32;
                return;
            }
            hp_apply(self.0.0, packet.as_mut_ptr(), packet.len(), pn_off, 1)
        }
    }
    fn sample_size(&self) -> usize {
        16
    }
}

struct Pk {
    h: Handle,
    conf: u64,
    integ: u64,
    gen_: u32,
    rx: Option<Arc<RxState>>, // 1-RTT receive keys only
}

impl Pk {
    fn opened(&self, pn: u64) {
        if let Some(r) = &self.rx {
            r.largest.fetch_max(pn, Relaxed);
            if self.gen_ > r.gen_.load(Relaxed) {
                r.gen_.store(self.gen_, Relaxed);
                r.pk.store(self.h.0, Relaxed);
            }
        }
    }
}

impl PacketKey for Pk {
    fn encrypt(&self, pn: u64, buf: &mut [u8], header_len: usize) {
        unsafe {
            SEALS.push(Seal {
                addr: buf.as_ptr() as usize as u64,
                pn,
                len: buf.len() as u32,
                hdr: header_len as u32,
                pn_off: 0,
                pk: self.h.0,
                hp: 0,
                _pad: 0,
            })
        }
    }
    fn decrypt(&self, pn: u64, header: &[u8], payload: &mut BytesMut) -> Result<(), CryptoError> {
        if payload.len() < 16 {
            return Err(CryptoError);
        }
        match current(header.as_ptr()) {
            Some(o) if o.status == O_OK && o.pn == pn => (),
            Some(o) if o.status >= O_OK => return Err(CryptoError),
            _ => {
                let ok = unsafe {
                    open(self.h.0, pn, header.as_ptr(), header.len(), payload.as_mut_ptr(), payload.len())
                };
                if ok == 0 {
                    return Err(CryptoError);
                }
            }
        }
        self.opened(pn);
        payload.truncate(payload.len() - 16);
        Ok(())
    }
    fn tag_len(&self) -> usize {
        16
    }
    fn confidentiality_limit(&self) -> u64 {
        self.conf
    }
    fn integrity_limit(&self) -> u64 {
        self.integ
    }
}

fn keys(r: &KeyRes, rx: Option<Arc<RxState>>) -> Keys {
    let pk = |h, rx| -> Box<dyn PacketKey> {
        Box::new(Pk { h: Handle(h), conf: r.conf_limit, integ: r.integ_limit, gen_: 0, rx })
    };
    Keys {
        header: KeyPair { local: Box::new(Hp(Handle(r.hp_local))), remote: Box::new(Hp(Handle(r.hp_remote))) },
        packet: KeyPair { local: pk(r.pk_local, None), remote: pk(r.pk_remote, rx) },
    }
}

struct Server;

fn initial(version: u32, cid: &ConnectionId) -> Option<Keys> {
    let mut r = KeyRes::default();
    if unsafe { initial_keys(version, cid.as_ptr(), cid.len(), &mut r) } == 0 {
        return None;
    }
    Some(keys(&r, None))
}

impl crypto::ServerConfig for Server {
    fn initial_keys(&self, version: u32, cid: &ConnectionId) -> Result<Keys, UnsupportedVersion> {
        initial(version, cid).ok_or(UnsupportedVersion)
    }
    fn retry_tag(&self, _: u32, _: &ConnectionId, _: &[u8]) -> [u8; 16] {
        unreachable!("no Retry here")
    }
    fn start_session(self: Arc<Self>, version: u32, params: &TransportParameters) -> Box<dyn crypto::Session> {
        let mut p = Vec::new();
        params.write(&mut p);
        let rx = Arc::new(RxState::default());
        unsafe { LAST = Some(rx.clone()) };
        Box::new(Session {
            version,
            h: Handle(unsafe { hs_new(version, p.as_ptr(), p.len()) }),
            handshaking: true,
            told: false,
            gen_: 0,
            rx,
        })
    }
}

struct Session {
    version: u32,
    h: Handle,
    handshaking: bool,
    told: bool,
    gen_: u32,
    rx: Arc<RxState>,
}

/// A flight of the server: certificate chain and the rest.
const FLIGHT: usize = 16384;

impl crypto::Session for Session {
    fn initial_keys(&self, cid: &ConnectionId, _: Side) -> Keys {
        initial(self.version, cid).unwrap()
    }
    fn handshake_data(&self) -> Option<Box<dyn Any>> {
        None
    }
    fn peer_identity(&self) -> Option<Box<dyn Any>> {
        None
    }
    fn early_crypto(&self) -> Option<(Box<dyn HeaderKey>, Box<dyn PacketKey>)> {
        None
    }
    fn early_data_accepted(&self) -> Option<bool> {
        None
    }
    fn is_handshaking(&self) -> bool {
        self.handshaking
    }
    fn read_handshake(&mut self, buf: &[u8]) -> Result<bool, TransportError> {
        let f = unsafe { hs_read(self.h.0, buf.as_ptr(), buf.len()) };
        if f & H_ERROR != 0 {
            let code = match (f >> 8) as u8 {
                0 => TransportErrorCode::PROTOCOL_VIOLATION,
                a => TransportErrorCode::crypto(a),
            };
            return Err(TransportError { code, frame: None, reason: String::from("TLS") });
        }
        self.handshaking = f & H_HANDSHAKING != 0;
        Ok(f & H_DATA_READY != 0 && !std::mem::replace(&mut self.told, true))
    }
    fn transport_parameters(&self) -> Result<Option<TransportParameters>, TransportError> {
        let mut b = [0u8; 2048];
        let n = unsafe { hs_params(self.h.0, b.as_mut_ptr(), b.len()) };
        if n < 0 {
            return Ok(None);
        }
        Ok(Some(TransportParameters::read(Side::Server, &mut &b[..n as usize])?))
    }
    fn write_handshake(&mut self, buf: &mut Vec<u8>) -> Option<Keys> {
        let mut r = KeyRes::default();
        buf.reserve(FLIGHT);
        unsafe {
            let n = hs_write(self.h.0, buf.as_mut_ptr().add(buf.len()), FLIGHT, &mut r);
            buf.set_len(buf.len() + n);
        }
        self.handshaking = r.flags & H_HANDSHAKING != 0;
        match r.kind {
            0 => None,
            1 => Some(keys(&r, None)),
            _ => {
                self.rx.hp.store(r.hp_remote, Relaxed);
                self.rx.pk.store(r.pk_remote, Relaxed);
                Some(keys(&r, Some(self.rx.clone())))
            }
        }
    }
    fn next_1rtt_keys(&mut self) -> Option<KeyPair<Box<dyn PacketKey>>> {
        let mut r = KeyRes::default();
        unsafe { hs_next_keys(self.h.0, &mut r) };
        if r.kind == 0 {
            return None;
        }
        self.gen_ += 1;
        let pk = |h, rx| -> Box<dyn PacketKey> {
            Box::new(Pk { h: Handle(h), conf: r.conf_limit, integ: r.integ_limit, gen_: self.gen_, rx })
        };
        Some(KeyPair { local: pk(r.pk_local, None), remote: pk(r.pk_remote, Some(self.rx.clone())) })
    }
    fn is_valid_retry(&self, _: &ConnectionId, _: &[u8], _: &[u8]) -> bool {
        false
    }
    fn export_keying_material(&self, _: &mut [u8], _: &[u8], _: &[u8]) -> Result<(), ExportKeyingMaterialError> {
        Err(ExportKeyingMaterialError)
    }
}
