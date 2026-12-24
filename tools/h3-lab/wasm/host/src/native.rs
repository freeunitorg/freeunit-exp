//! The core in our own address space.

use bytes::Bytes;
use h3core::abi::*;
use h3core::{Config, Core, Env};
use std::sync::Arc;

pub struct NativeEnv(Arc<h3core::tls::Server>);

impl Env for NativeEnv {
    type Tag = ();
    fn server_crypto(&self) -> Arc<dyn quinn_proto::crypto::ServerConfig> {
        self.0.clone()
    }
    fn tag(&mut self) {}
    fn pre_add(&mut self, _: &(), _: &[u8]) {}
    fn pre_run(&mut self) {}
    fn pre_select(&mut self, _: usize) {}
    fn pre_end(&mut self) {}
    fn body(&self, off: usize, len: usize) -> Bytes {
        // lab_body never moves, and off + len <= LAB_BODY_MAX.
        Bytes::from_static(unsafe { std::slice::from_raw_parts(crate::lab_body.add(off), len) })
    }
    fn crash(&self, _: &[u8]) {
        std::process::abort() // what such a bug would do here
    }
}

pub struct Factory {
    server: Arc<h3core::tls::Server>,
    cfg: Config,
}

pub struct Guest(Box<Core<NativeEnv>>);

impl Factory {
    pub fn new(o: crate::Opts) -> Result<Factory, String> {
        let p = crate::crypto_provider();
        let server = Arc::new(h3core::tls::Server::new(p, &o.cert, &o.key, false)?);
        Ok(Factory { server, cfg: Config { gso: o.gso, traps: o.traps, idle_ms: o.idle_ms, reset_key: o.reset_key } })
    }
    pub fn start(&self, now: u64) -> Result<Guest, String> {
        Ok(Guest(Core::new(NativeEnv(self.server.clone()), &self.cfg, now)))
    }
}

impl Guest {
    pub fn ctl(&mut self) -> Result<&mut Ctl, String> {
        Ok(&mut self.0.ctl)
    }
    pub fn bytes(&mut self, addr: u64, len: usize) -> Result<*mut u8, String> {
        let _ = len;
        Ok(addr as usize as *mut u8)
    }
    pub fn run(&mut self, flags: u32, now: u64, n_rx: usize, n_resp: usize) -> Result<(), String> {
        self.0.run(flags, now, n_rx, n_resp);
        Ok(())
    }
    pub fn close(&mut self, now: u64) -> Result<(), String> {
        self.0.close_all(now);
        Ok(())
    }
    pub fn seal(&mut self) -> Result<(), String> {
        Ok(())
    }
    pub fn crossings(&self) -> [u64; 5] {
        [0; 5]
    }
}
