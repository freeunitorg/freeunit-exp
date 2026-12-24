//! What the host and the core share.  Plain memory: the host reads and writes
//! these structures in the memory of the core (linear memory of the guest, or
//! the same address space for the native build).  Addresses are u64, so that
//! one layout serves both.  A host must check every address of a guest.

pub const RXV: usize = 32; // messages per recvmmsg()
pub const RXBUF: usize = 65536; // one GRO datagram train
pub const RESPV: usize = 512; // answers per call
pub const INLINE_CAP: usize = 512 * 1024; // bodies that travel with the answers
pub const INLINE_MAX: usize = 16384; // the largest such body
pub const TXARENA: usize = 1 << 20;
pub const BODY_MAX: u64 = 64 << 20;

/// run() flags.
pub const F_NO_TX: u32 = 1; // the socket is blocked: queue, do not build datagrams
pub const F_FORCE_TX: u32 = 2; // build datagrams even if new requests came up

/// init flags.
pub const I_TRAPS: u32 = 1; // /trap, /oom, /spin, /oob are armed
pub const I_CHACHA: u32 = 2; // softcrypto: prefer ChaCha20-Poly1305

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Addr {
    pub ip: [u8; 16],
    pub port: u16, // host order
    pub v6: u8,
    pub ecn: u8,
    pub _pad: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct RxMsg {
    pub from: Addr,
    pub len: u32,
    pub seg: u32, // GRO segment size
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Resp {
    pub token: u64,
    pub size: u64,
    pub inline_off: u32, // in the inline area
    pub inline_len: u32, // 0 or the whole body
    pub status: u32,
    pub _pad: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Req {
    pub token: u64,
    pub size: u64,
}

/// One sendmsg(): `len` bytes, cut every `seg` bytes (UDP_SEGMENT).
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Tx {
    pub to: Addr,
    pub addr: u64,
    pub len: u32,
    pub seg: u32,
}

/// Packet protection that the host must do before it sends (hostcrypto).
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Seal {
    pub addr: u64,
    pub pn: u64,
    pub len: u32, // whole packet with the 16 bytes for the tag
    pub hdr: u32,
    pub pn_off: u32,
    pub pk: u32,
    pub hp: u32,
    pub _pad: u32,
}

pub const O_NONE: u32 = 0; // not touched
pub const O_HEADER: u32 = 1; // header protection removed only: other key phase
pub const O_OK: u32 = 2;
pub const O_FAIL: u32 = 3;

/// Short-header packets that the host opens in one call (hostcrypto).
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Open {
    pub addr: u64,
    pub largest: u64,
    pub pn: u64, // out
    pub len: u32,
    pub pn_off: u32,
    pub hp: u32,
    pub pk: u32,
    pub phase: u32,
    pub status: u32, // out, O_*
}

/// Result of the host's key functions.
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct KeyRes {
    pub hp_local: u32,
    pub hp_remote: u32,
    pub pk_local: u32,
    pub pk_remote: u32,
    pub kind: u32, // 0 none, 1 handshake, 2 1-RTT
    pub flags: u32, // H_*
    pub conf_limit: u64,
    pub integ_limit: u64,
}

pub const H_DATA_READY: u32 = 1;
pub const H_HANDSHAKING: u32 = 2;
pub const H_ERROR: u32 = 4; // alert in bits 8..16

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct List {
    pub addr: u64,
    pub n: u64,
}

#[repr(C)]
pub struct Ctl {
    pub rx_buf: [u64; RXV],
    pub rx: [RxMsg; RXV],
    pub resp: [Resp; RESPV],
    pub inline_addr: u64,

    pub reqs: List,
    pub tx: List,
    pub seals: List,
    pub frees: List, // u32 handles, to be freed after the seals
    pub deadline: u64,
    pub conns: u64,
    pub conns_now: u64,
    pub more: u32, // the arena is full: send, then call again
    pub want_tx: u32, // connections wait for a call without F_NO_TX
}
