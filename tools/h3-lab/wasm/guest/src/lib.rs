//! The WebAssembly guest: h3core behind three exports.  Single-threaded, so the
//! statics below have one user at a time.
#![allow(static_mut_refs)]

#[cfg(feature = "hostcrypto")]
mod hostcrypto;
#[cfg(feature = "softcrypto")]
mod softcrypto;

#[cfg(feature = "hostcrypto")]
use hostcrypto as backend;
#[cfg(feature = "softcrypto")]
use softcrypto as backend;

use bytes::Bytes;
use h3core::abi::*;
use h3core::{Config, Core};

#[link(wasm_import_module = "lab")]
unsafe extern "C" {
    /// Copies response body bytes from the host into our memory.
    fn body_read(dst: *mut u8, off: u64, len: usize);
}

const CHUNK: usize = 65536;

fn body(off: usize, len: usize) -> Bytes {
    let n = len.min(CHUNK);
    let mut v: Vec<u8> = Vec::with_capacity(n);
    unsafe {
        body_read(v.as_mut_ptr(), off as u64, n);
        v.set_len(n);
    }
    v.into()
}

fn crash(how: &[u8]) {
    match how {
        b"/oom" => {
            let mut keep = Vec::new();
            loop {
                keep.push(vec![1u8; 1 << 20]);
            }
        }
        b"/spin" => loop {
            std::hint::black_box(0);
        },
        b"/oob" => unsafe { std::ptr::write_volatile(0xffff_fff0usize as *mut u64, 1) },
        _ => core::arch::wasm32::unreachable(),
    }
}

static mut CORE: Option<Box<Core<backend::Guest>>> = None;

/// Memory for the arguments of lab_init().
#[unsafe(no_mangle)]
pub extern "C" fn lab_alloc(n: usize) -> *mut u8 {
    Vec::leak(vec![0u8; n]).as_mut_ptr()
}

/// `seed`: 32 bytes, the stateless reset key.  `pem`: certificate, then key
/// (softcrypto only).  Returns the address of the control block or 0.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn lab_init(
    now: u64,
    flags: u32,
    gso: u32,
    idle_ms: u32,
    seed: *const u8,
    cert: *const u8,
    cert_len: usize,
    key: *const u8,
    key_len: usize,
) -> *const Ctl {
    let mut reset_key = [0; 32];
    unsafe {
        reset_key.copy_from_slice(std::slice::from_raw_parts(seed, 32));
        let cert = std::slice::from_raw_parts(cert, cert_len);
        let key = std::slice::from_raw_parts(key, key_len);
        let Ok(env) = backend::Guest::new(cert, key, flags) else { return std::ptr::null() };
        let cfg = Config { gso: gso != 0, traps: flags & I_TRAPS != 0, idle_ms, reset_key };
        CORE = Some(Core::new(env, &cfg, now));
        backend::publish(&mut CORE.as_mut().unwrap().ctl);
        &*CORE.as_ref().unwrap().ctl
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn lab_run(flags: u32, now: u64, n_rx: usize, n_resp: usize) {
    unsafe {
        backend::begin();
        let c = CORE.as_mut().unwrap();
        c.run(flags, now, n_rx, n_resp);
        backend::publish(&mut c.ctl);
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn lab_close(now: u64) {
    unsafe { CORE.as_mut().unwrap().close_all(now) }
}
