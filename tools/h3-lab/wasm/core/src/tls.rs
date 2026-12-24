//! quinn_proto::crypto over rustls, for any rustls CryptoProvider.
//! (quinn's own glue exists only with ring or aws-lc-rs.)

use bytes::BytesMut;
use quinn_proto::crypto::{self, CryptoError, ExportKeyingMaterialError, KeyPair, Keys, UnsupportedVersion};
use quinn_proto::transport_parameters::TransportParameters;
use quinn_proto::{ConnectionId, Side, TransportError, TransportErrorCode};
use rustls::pki_types::{CertificateDer, PrivateKeyDer, pem::PemObject};
use rustls::quic::{HeaderProtectionKey, KeyChange, PacketKey, Secrets, ServerConnection, Suite, Version};
use std::any::Any;
use std::sync::Arc;

struct Pk(Box<dyn PacketKey>);
struct Hp(Box<dyn HeaderProtectionKey>);

impl crypto::PacketKey for Pk {
    fn encrypt(&self, pn: u64, buf: &mut [u8], header_len: usize) {
        let (h, rest) = buf.split_at_mut(header_len);
        let (p, t) = rest.split_at_mut(rest.len() - self.0.tag_len());
        let tag = self.0.encrypt_in_place(pn, h, p).unwrap();
        t.copy_from_slice(tag.as_ref());
    }
    fn decrypt(&self, pn: u64, header: &[u8], payload: &mut BytesMut) -> Result<(), CryptoError> {
        let n = self.0.decrypt_in_place(pn, header, payload).map_err(|_| CryptoError)?.len();
        payload.truncate(n);
        Ok(())
    }
    fn tag_len(&self) -> usize {
        self.0.tag_len()
    }
    fn confidentiality_limit(&self) -> u64 {
        self.0.confidentiality_limit()
    }
    fn integrity_limit(&self) -> u64 {
        self.0.integrity_limit()
    }
}

/// (sample, first byte, packet number bytes)
pub fn hp_split(packet: &mut [u8], pn_off: usize, sample: usize) -> (&[u8], &mut u8, &mut [u8]) {
    let (h, s) = packet.split_at_mut(pn_off + 4);
    let (first, rest) = h.split_at_mut(1);
    (&s[..sample], &mut first[0], &mut rest[pn_off - 1..])
}

impl crypto::HeaderKey for Hp {
    fn decrypt(&self, pn_off: usize, packet: &mut [u8]) {
        let (s, f, pn) = hp_split(packet, pn_off, self.0.sample_len());
        self.0.decrypt_in_place(s, f, pn).unwrap();
    }
    fn encrypt(&self, pn_off: usize, packet: &mut [u8]) {
        let (s, f, pn) = hp_split(packet, pn_off, self.0.sample_len());
        self.0.encrypt_in_place(s, f, pn).unwrap();
    }
    fn sample_size(&self) -> usize {
        self.0.sample_len()
    }
}

fn pair(k: rustls::quic::Keys) -> Keys {
    Keys {
        header: KeyPair { local: Box::new(Hp(k.local.header)), remote: Box::new(Hp(k.remote.header)) },
        packet: KeyPair { local: Box::new(Pk(k.local.packet)), remote: Box::new(Pk(k.remote.packet)) },
    }
}

pub fn version(v: u32) -> Option<Version> {
    match v {
        0xff00_001d..=0xff00_0020 => Some(Version::V1Draft),
        0x0000_0001 | 0xff00_0021..=0xff00_0022 => Some(Version::V1),
        _ => None,
    }
}

pub struct Server {
    cfg: Arc<rustls::ServerConfig>,
    initial: Suite,
}

/// The rustls configuration for HTTP/3 and the suite of the Initial packets.
pub fn server_config(
    provider: rustls::crypto::CryptoProvider,
    cert: &[u8],
    key: &[u8],
    own_order: bool,
) -> Result<(Arc<rustls::ServerConfig>, Suite), String> {
    let initial = provider
        .cipher_suites
        .iter()
        .filter_map(|s| s.tls13())
        .find(|s| s.common.suite == rustls::CipherSuite::TLS13_AES_128_GCM_SHA256)
        .and_then(|s| s.quic_suite())
        .ok_or("no AES-128-GCM for QUIC")?;
    let certs: Vec<CertificateDer<'static>> =
        CertificateDer::pem_slice_iter(cert).collect::<Result<_, _>>().map_err(|e| e.to_string())?;
    let key = PrivateKeyDer::from_pem_slice(key).map_err(|e| e.to_string())?;
    let mut cfg = rustls::ServerConfig::builder_with_provider(Arc::new(provider))
        .with_protocol_versions(&[&rustls::version::TLS13])
        .map_err(|e| e.to_string())?
        .with_no_client_auth()
        .with_single_cert(certs, key)
        .map_err(|e| e.to_string())?;
    cfg.ignore_client_order = own_order;
    cfg.alpn_protocols = vec![b"h3".to_vec()];
    Ok((Arc::new(cfg), initial))
}

impl Server {
    pub fn new(provider: rustls::crypto::CryptoProvider, cert: &[u8], key: &[u8], own_order: bool) -> Result<Server, String> {
        let (cfg, initial) = server_config(provider, cert, key, own_order)?;
        Ok(Server { cfg, initial })
    }
}

impl crypto::ServerConfig for Server {
    fn initial_keys(&self, v: u32, cid: &ConnectionId) -> Result<Keys, UnsupportedVersion> {
        let v = version(v).ok_or(UnsupportedVersion)?;
        Ok(pair(self.initial.keys(cid, rustls::Side::Server, v)))
    }
    fn retry_tag(&self, _: u32, _: &ConnectionId, _: &[u8]) -> [u8; 16] {
        unreachable!("no Retry here")
    }
    fn start_session(self: Arc<Self>, v: u32, params: &TransportParameters) -> Box<dyn crypto::Session> {
        let v = version(v).unwrap(); // initial_keys() has checked it
        let mut p = Vec::new();
        params.write(&mut p);
        Box::new(Session {
            version: v,
            initial: self.initial,
            inner: ServerConnection::new(self.cfg.clone(), v, p).unwrap(),
            next: None,
            told: false,
        })
    }
}

struct Session {
    version: Version,
    initial: Suite,
    inner: ServerConnection,
    next: Option<Secrets>,
    told: bool,
}

impl crypto::Session for Session {
    fn initial_keys(&self, cid: &ConnectionId, _: Side) -> Keys {
        pair(self.initial.keys(cid, rustls::Side::Server, self.version))
    }
    fn handshake_data(&self) -> Option<Box<dyn Any>> {
        None
    }
    fn peer_identity(&self) -> Option<Box<dyn Any>> {
        None
    }
    fn early_crypto(&self) -> Option<(Box<dyn crypto::HeaderKey>, Box<dyn crypto::PacketKey>)> {
        None
    }
    fn early_data_accepted(&self) -> Option<bool> {
        None
    }
    fn is_handshaking(&self) -> bool {
        self.inner.is_handshaking()
    }
    #[allow(deprecated)] // quinn does not say in which space the bytes came
    fn read_handshake(&mut self, buf: &[u8]) -> Result<bool, TransportError> {
        self.inner.read_hs(buf).map_err(|e| match self.inner.alert() {
            Some(a) => TransportError { code: TransportErrorCode::crypto(a.into()), frame: None, reason: e.to_string() },
            None => TransportError { code: TransportErrorCode::PROTOCOL_VIOLATION, frame: None, reason: e.to_string() },
        })?;
        if !self.told && self.inner.alpn_protocol().is_some() {
            self.told = true;
            return Ok(true);
        }
        Ok(false)
    }
    fn transport_parameters(&self) -> Result<Option<TransportParameters>, TransportError> {
        match self.inner.quic_transport_parameters() {
            None => Ok(None),
            Some(mut b) => Ok(Some(TransportParameters::read(Side::Server, &mut b)?)),
        }
    }
    fn write_handshake(&mut self, buf: &mut Vec<u8>) -> Option<Keys> {
        Some(pair(match self.inner.write_hs(buf)? {
            KeyChange::Handshake { keys } => keys,
            KeyChange::OneRtt { keys, next } => {
                self.next = Some(next);
                keys
            }
        }))
    }
    fn next_1rtt_keys(&mut self) -> Option<KeyPair<Box<dyn crypto::PacketKey>>> {
        let k = self.next.as_mut()?.next_packet_keys();
        Some(KeyPair { local: Box::new(Pk(k.local)), remote: Box::new(Pk(k.remote)) })
    }
    fn is_valid_retry(&self, _: &ConnectionId, _: &[u8], _: &[u8]) -> bool {
        false
    }
    fn export_keying_material(&self, _: &mut [u8], _: &[u8], _: &[u8]) -> Result<(), ExportKeyingMaterialError> {
        Err(ExportKeyingMaterialError)
    }
}
