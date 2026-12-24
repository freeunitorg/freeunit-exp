//! Everything in the guest: rustls with the RustCrypto provider.  That provider
//! has no QUIC keys, so they are here.

use aes_gcm::aead::{AeadInPlace, KeyInit};
use aes_gcm::{Aes128Gcm, Aes256Gcm};
use bytes::Bytes;
use chacha20::ChaCha20;
use chacha20::cipher::{BlockEncrypt, KeyIvInit, StreamCipher, StreamCipherSeek};
use chacha20poly1305::ChaCha20Poly1305;
use h3core::Env;
use h3core::abi::*;
use rustls::crypto::CryptoProvider;
use rustls::crypto::cipher::{AeadKey, Iv, Nonce};
use rustls::quic::{Algorithm, HeaderProtectionKey, PacketKey, Tag};
use rustls::{CipherSuite, Error, SupportedCipherSuite, Tls13CipherSuite};
use std::sync::Arc;

pub unsafe fn begin() {}
pub unsafe fn publish(_: &mut Ctl) {}

pub struct Guest(Arc<h3core::tls::Server>);

impl Guest {
    pub fn new(cert: &[u8], key: &[u8], flags: u32) -> Result<Guest, ()> {
        let p = provider(flags & I_CHACHA != 0);
        h3core::tls::Server::new(p, cert, key, flags & I_CHACHA != 0).map(|s| Guest(Arc::new(s))).map_err(|e| eprintln!("{e}"))
    }
}

impl Env for Guest {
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
        crate::body(off, len)
    }
    fn crash(&self, how: &[u8]) {
        crate::crash(how)
    }
}

fn provider(chacha_first: bool) -> CryptoProvider {
    let mut p = rustls_rustcrypto::provider();
    p.cipher_suites = p
        .cipher_suites
        .iter()
        .filter_map(|s| {
            let SupportedCipherSuite::Tls13(s) = s;
            let quic: &'static dyn Algorithm = match s.common.suite {
                CipherSuite::TLS13_AES_128_GCM_SHA256 => &Alg::Aes128,
                CipherSuite::TLS13_AES_256_GCM_SHA384 => &Alg::Aes256,
                _ => &Alg::ChaCha,
            };
            let c = &s.common;
            Some(SupportedCipherSuite::Tls13(Box::leak(Box::new(Tls13CipherSuite {
                common: rustls::crypto::CipherSuiteCommon {
                    suite: c.suite,
                    hash_provider: c.hash_provider,
                    confidentiality_limit: c.confidentiality_limit,
                },
                hkdf_provider: s.hkdf_provider,
                aead_alg: s.aead_alg,
                quic: Some(quic),
            }))))
        })
        .collect();
    if chacha_first {
        p.cipher_suites.sort_by_key(|s| s.suite() != CipherSuite::TLS13_CHACHA20_POLY1305_SHA256);
    }
    p
}

enum Alg {
    Aes128,
    Aes256,
    ChaCha,
}

impl Algorithm for Alg {
    fn packet_key(&self, key: AeadKey, iv: Iv) -> Box<dyn PacketKey> {
        let k = key.as_ref();
        match self {
            Alg::Aes128 => Box::new(Pk { c: Aes128Gcm::new_from_slice(&k[..16]).unwrap(), iv, conf: 1 << 23, integ: 1 << 52 }),
            Alg::Aes256 => Box::new(Pk { c: Aes256Gcm::new_from_slice(k).unwrap(), iv, conf: 1 << 23, integ: 1 << 52 }),
            Alg::ChaCha => {
                Box::new(Pk { c: ChaCha20Poly1305::new_from_slice(k).unwrap(), iv, conf: u64::MAX, integ: 1 << 36 })
            }
        }
    }
    fn header_protection_key(&self, key: AeadKey) -> Box<dyn HeaderProtectionKey> {
        let k = key.as_ref();
        Box::new(match self {
            Alg::Aes128 => Hp::A128(aes::Aes128::new_from_slice(&k[..16]).unwrap()),
            Alg::Aes256 => Hp::A256(aes::Aes256::new_from_slice(k).unwrap()),
            Alg::ChaCha => Hp::ChaCha(k.try_into().unwrap()),
        })
    }
    fn aead_key_len(&self) -> usize {
        match self {
            Alg::Aes128 => 16,
            _ => 32,
        }
    }
}

struct Pk<C> {
    c: C,
    iv: Iv,
    conf: u64,
    integ: u64,
}

impl<C> PacketKey for Pk<C>
where
    C: AeadInPlace<NonceSize = aes_gcm::aead::consts::U12, TagSize = aes_gcm::aead::consts::U16> + Send + Sync,
{
    fn encrypt_in_place(&self, pn: u64, header: &[u8], payload: &mut [u8]) -> Result<Tag, Error> {
        let n = Nonce::new(&self.iv, pn).0;
        let t = self.c.encrypt_in_place_detached(&n.into(), header, payload).map_err(|_| Error::EncryptError)?;
        Ok(Tag::from(&t[..]))
    }
    fn decrypt_in_place<'a>(&self, pn: u64, header: &[u8], payload: &'a mut [u8]) -> Result<&'a [u8], Error> {
        let n = Nonce::new(&self.iv, pn).0;
        let at = payload.len().checked_sub(16).ok_or(Error::DecryptError)?;
        let (p, t) = payload.split_at_mut(at);
        let t = aes_gcm::Tag::clone_from_slice(t);
        self.c.decrypt_in_place_detached(&n.into(), header, p, &t).map_err(|_| Error::DecryptError)?;
        Ok(p)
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

enum Hp {
    A128(aes::Aes128),
    A256(aes::Aes256),
    ChaCha([u8; 32]),
}

impl Hp {
    fn mask(&self, sample: &[u8]) -> [u8; 5] {
        let mut m = [0; 5];
        match self {
            Hp::A128(c) => {
                let mut b = aes::Block::clone_from_slice(sample);
                c.encrypt_block(&mut b);
                m.copy_from_slice(&b[..5]);
            }
            Hp::A256(c) => {
                let mut b = aes::Block::clone_from_slice(sample);
                c.encrypt_block(&mut b);
                m.copy_from_slice(&b[..5]);
            }
            Hp::ChaCha(k) => {
                let ctr = u32::from_le_bytes(sample[..4].try_into().unwrap());
                let mut c = ChaCha20::new_from_slices(k, &sample[4..16]).unwrap();
                c.seek(u64::from(ctr) * 64);
                c.apply_keystream(&mut m);
            }
        }
        m
    }
}

fn xor(pn: &mut [u8], len: usize, m: &[u8]) {
    for (p, m) in pn.iter_mut().zip(m).take(len) {
        *p ^= m;
    }
}

impl HeaderProtectionKey for Hp {
    fn encrypt_in_place(&self, sample: &[u8], first: &mut u8, pn: &mut [u8]) -> Result<(), Error> {
        let m = self.mask(sample);
        let len = (*first & 3) as usize + 1;
        *first ^= m[0] & if *first & 0x80 != 0 { 0x0f } else { 0x1f };
        xor(pn, len, &m[1..]);
        Ok(())
    }
    fn decrypt_in_place(&self, sample: &[u8], first: &mut u8, pn: &mut [u8]) -> Result<(), Error> {
        let m = self.mask(sample);
        *first ^= m[0] & if *first & 0x80 != 0 { 0x0f } else { 0x1f };
        xor(pn, (*first & 3) as usize + 1, &m[1..]);
        Ok(())
    }
    fn sample_len(&self) -> usize {
        16
    }
}
