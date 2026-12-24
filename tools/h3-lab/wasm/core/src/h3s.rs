//! HTTP/3 framing without I/O.  QPACK comes from the h3 crate (stateless
//! functions: static table and Huffman, no dynamic table).

use bytes::Buf;
use h3::qpack::{self, HeaderField};

pub const NO_ERROR: u32 = 0x100;
pub const STREAM_CREATION_ERROR: u32 = 0x103;
pub const CLOSED_CRITICAL_STREAM: u32 = 0x104;
pub const FRAME_UNEXPECTED: u32 = 0x105;
pub const FRAME_ERROR: u32 = 0x106;
pub const EXCESSIVE_LOAD: u32 = 0x107;
pub const SETTINGS_ERROR: u32 = 0x109;
pub const MISSING_SETTINGS: u32 = 0x10a;
pub const REQUEST_INCOMPLETE: u32 = 0x10d;
pub const MESSAGE_ERROR: u32 = 0x10e;
pub const QPACK_DECOMPRESSION_FAILED: u32 = 0x200;
pub const QPACK_ENCODER_STREAM_ERROR: u32 = 0x201;
pub const QPACK_DECODER_STREAM_ERROR: u32 = 0x202;

const MAX_SECTION: u64 = 16384;

/// Control stream: type 0, SETTINGS { QPACK_MAX_TABLE_CAPACITY 0,
/// MAX_FIELD_SECTION_SIZE 16384, QPACK_BLOCKED_STREAMS 0 }.
pub const CONTROL: &[u8] = &[0x00, 0x04, 0x09, 0x01, 0x00, 0x06, 0x80, 0x00, 0x40, 0x00, 0x07, 0x00];

pub enum Err {
    Conn(u32),
    Stream(u32),
}

pub fn varint(b: &[u8]) -> Option<(u64, usize)> {
    let f = *b.first()?;
    let n = 1usize << (f >> 6);
    if b.len() < n {
        return None;
    }
    let mut v = u64::from(f & 0x3f);
    for x in &b[1..n] {
        v = v << 8 | u64::from(*x);
    }
    Some((v, n))
}

pub fn put_varint(b: &mut Vec<u8>, v: u64) {
    if v < 1 << 6 {
        b.push(v as u8);
    } else if v < 1 << 14 {
        b.extend_from_slice(&(v as u16 | 0x4000).to_be_bytes());
    } else if v < 1 << 30 {
        b.extend_from_slice(&(v as u32 | 0x8000_0000).to_be_bytes());
    } else {
        b.extend_from_slice(&(v | 0xc000_0000_0000_0000).to_be_bytes());
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Request,
    UniNew,
    Control,
    QpackEnc,
    QpackDec,
    Ignore,
}

pub enum Got {
    Request(Vec<u8>), // :path
    Refuse, // unknown unidirectional stream: STOP_SENDING
}

/// The receiving half of one stream.
pub struct Rx {
    kind: Kind,
    seen: bool, // HEADERS or SETTINGS
    trailers: bool,
    skip: u64,
    carry: Vec<u8>,
}

/// Which unidirectional streams of the peer exist.
#[derive(Default)]
pub struct Uni {
    seen: [bool; 4],
}

impl Rx {
    pub fn new(uni: bool) -> Rx {
        Rx {
            kind: if uni { Kind::UniNew } else { Kind::Request },
            seen: false,
            trailers: false,
            skip: 0,
            carry: Vec::new(),
        }
    }

    pub fn critical(&self) -> bool {
        matches!(self.kind, Kind::Control | Kind::QpackEnc | Kind::QpackDec)
    }

    pub fn feed(&mut self, uni: &mut Uni, mut data: &[u8]) -> Result<Option<Got>, Err> {
        if self.carry.is_empty() {
            let mut p = data;
            let r = self.parse(uni, &mut p);
            self.carry.extend_from_slice(p);
            return r;
        }
        // Rare: a frame split over packets.
        if self.skip > 0 {
            let n = self.skip.min(data.len() as u64) as usize;
            self.skip -= n as u64;
            data = &data[n..];
        }
        let mut all = std::mem::take(&mut self.carry);
        all.extend_from_slice(data);
        let mut p = &all[..];
        let r = self.parse(uni, &mut p);
        self.carry = p.to_vec();
        r
    }

    /// End of the stream.
    pub fn fin(&self) -> Result<(), Err> {
        if self.critical() {
            return Err(Err::Conn(CLOSED_CRITICAL_STREAM));
        }
        if self.kind == Kind::Request {
            if self.skip > 0 || !self.carry.is_empty() {
                return Err(Err::Conn(FRAME_ERROR));
            }
            if !self.seen {
                return Err(Err::Stream(REQUEST_INCOMPLETE));
            }
        }
        Ok(())
    }

    fn parse(&mut self, uni: &mut Uni, p: &mut &[u8]) -> Result<Option<Got>, Err> {
        let mut got = None;

        if self.kind == Kind::UniNew {
            let Some((t, n)) = varint(p) else {
                return Ok(None);
            };
            *p = &p[n..];
            self.kind = match t {
                0 => Kind::Control,
                1 => return Err(Err::Conn(STREAM_CREATION_ERROR)), // push from a client
                2 => Kind::QpackEnc,
                3 => Kind::QpackDec,
                _ => Kind::Ignore,
            };
            if self.kind == Kind::Ignore {
                *p = &[];
                return Ok(Some(Got::Refuse));
            }
            if std::mem::replace(&mut uni.seen[t as usize], true) {
                return Err(Err::Conn(STREAM_CREATION_ERROR));
            }
        }

        match self.kind {
            Kind::Ignore => {
                *p = &[];
                return Ok(None);
            }
            Kind::QpackEnc => {
                // Our table has capacity 0: only "set capacity 0" is legal.
                if p.iter().any(|b| *b != 0x20) {
                    return Err(Err::Conn(QPACK_ENCODER_STREAM_ERROR));
                }
                *p = &[];
                return Ok(None);
            }
            Kind::QpackDec => {
                // Stream cancellations (01xxxxxx, prefix integer) are fine; the
                // rest refers to a table that we never used.
                while let Some(b) = p.first() {
                    if b & 0xc0 != 0x40 {
                        return Err(Err::Conn(QPACK_DECODER_STREAM_ERROR));
                    }
                    let mut n = 1;
                    if b & 0x3f == 0x3f {
                        loop {
                            let Some(c) = p.get(n) else {
                                return if n > 10 {
                                    Err(Err::Conn(QPACK_DECODER_STREAM_ERROR))
                                } else {
                                    Ok(None)
                                };
                            };
                            n += 1;
                            if c & 0x80 == 0 {
                                break;
                            }
                        }
                    }
                    *p = &p[n..];
                }
                return Ok(None);
            }
            _ => (),
        }

        loop {
            if self.skip > 0 {
                let n = self.skip.min(p.len() as u64) as usize;
                self.skip -= n as u64;
                *p = &p[n..];
            }
            if p.is_empty() {
                return Ok(got);
            }
            let Some((t, n)) = varint(p) else {
                return Ok(got);
            };
            let Some((len, m)) = varint(&p[n..]) else {
                return Ok(got);
            };
            let body = &p[n + m..];
            let control = self.kind == Kind::Control;

            if control && !self.seen && t != 0x04 {
                return Err(Err::Conn(MISSING_SETTINGS));
            }
            match t {
                0x00 => {
                    if control || !self.seen || self.trailers {
                        return Err(Err::Conn(FRAME_UNEXPECTED));
                    }
                    *p = body;
                    self.skip = len;
                }
                0x01 => {
                    if control || self.trailers {
                        return Err(Err::Conn(FRAME_UNEXPECTED));
                    }
                    if len > MAX_SECTION {
                        return Err(Err::Stream(EXCESSIVE_LOAD));
                    }
                    if (body.len() as u64) < len {
                        return Ok(got);
                    }
                    let block = &body[..len as usize];
                    *p = &body[len as usize..];
                    if self.seen {
                        self.trailers = true;
                        headers(block, true)?;
                    } else {
                        self.seen = true;
                        got = Some(Got::Request(headers(block, false)?));
                    }
                }
                0x04 => {
                    if !control || self.seen {
                        return Err(Err::Conn(FRAME_UNEXPECTED));
                    }
                    if len > 4096 {
                        return Err(Err::Conn(EXCESSIVE_LOAD));
                    }
                    if (body.len() as u64) < len {
                        return Ok(got);
                    }
                    settings(&body[..len as usize])?;
                    *p = &body[len as usize..];
                    self.seen = true;
                }
                // PUSH_PROMISE never from a client; HTTP/2 leftovers never.
                0x05 | 0x02 | 0x06 | 0x08 | 0x09 => return Err(Err::Conn(FRAME_UNEXPECTED)),
                0x03 | 0x07 | 0x0d if !control => return Err(Err::Conn(FRAME_UNEXPECTED)),
                _ => {
                    *p = body;
                    self.skip = len;
                }
            }
        }
    }
}

fn settings(mut b: &[u8]) -> Result<(), Err> {
    let mut seen = Vec::new();
    while !b.is_empty() {
        let (id, n) = varint(b).ok_or(Err::Conn(FRAME_ERROR))?;
        let (_, m) = varint(&b[n..]).ok_or(Err::Conn(FRAME_ERROR))?;
        b = &b[n + m..];
        if matches!(id, 2..=5) || seen.contains(&id) {
            return Err(Err::Conn(SETTINGS_ERROR));
        }
        seen.push(id);
    }
    Ok(())
}

/// Returns :path (empty for trailers).
fn headers(mut b: &[u8], trailers: bool) -> Result<Vec<u8>, Err> {
    let d = qpack::decode_stateless(&mut b, MAX_SECTION).map_err(|e| match e {
        qpack::DecoderError::HeaderTooLong(_) => Err::Stream(EXCESSIVE_LOAD),
        _ => Err::Conn(QPACK_DECOMPRESSION_FAILED),
    })?;
    debug_assert!(!b.has_remaining());

    let (mut method, mut scheme, mut path, mut auth, mut regular) = (None, false, None, false, false);
    const BAD: Err = Err::Stream(MESSAGE_ERROR);

    for f in d.fields {
        let (name, value) = f.into_inner();
        if name.first() == Some(&b':') {
            if regular || trailers {
                return Err(BAD);
            }
            let dup = match &name[..] {
                b":method" => method.replace(value).is_some(),
                b":scheme" => std::mem::replace(&mut scheme, true),
                b":path" => path.replace(value).is_some(),
                b":authority" => std::mem::replace(&mut auth, true),
                _ => true,
            };
            if dup {
                return Err(BAD);
            }
        } else {
            regular = true;
            if name.is_empty()
                || name.iter().any(|c| c.is_ascii_uppercase() || *c <= b' ')
                || matches!(&name[..], b"connection" | b"transfer-encoding" | b"upgrade" | b"keep-alive")
            {
                return Err(BAD);
            }
        }
    }
    if trailers {
        return Ok(Vec::new());
    }
    match (method, path) {
        (Some(_), Some(p)) if scheme && !p.is_empty() => Ok(p.into_owned()),
        _ => Err(BAD),
    }
}

/// HEADERS frame of the answer plus the header of its one DATA frame.
pub fn answer(out: &mut Vec<u8>, status: u32, size: u64) {
    let f = |n: &'static [u8], v: std::borrow::Cow<'static, [u8]>| HeaderField { name: n.into(), value: v };
    let st: std::borrow::Cow<'static, [u8]> = if status == 200 {
        b"200"[..].into()
    } else {
        format!("{:03}", status % 1000).into_bytes().into()
    };
    let fields = [
        f(b":status", st),
        f(b"server", b"lab-rust"[..].into()),
        f(b"content-type", b"text/plain"[..].into()),
        f(b"content-length", size.to_string().into_bytes().into()),
    ];
    let mut block = Vec::with_capacity(64);
    let _ = qpack::encode_stateless(&mut block, &fields);
    out.push(0x01);
    put_varint(out, block.len() as u64);
    out.extend_from_slice(&block);
    if size > 0 {
        out.push(0x00);
        put_varint(out, size);
    }
}
