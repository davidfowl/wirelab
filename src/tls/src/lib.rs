//! The TLS of our clients: rustls behind a few C functions. The policy of spec/TLS.md is here,
//! once, and not in the languages that call it.
//!
//! It never touches a socket and never waits. The caller brings the bytes that arrived and
//! takes the bytes to send. A connection belongs to one caller at a time.
//!
//! Every function takes pointers from the caller. They must be valid for the length beside
//! them, and a connection must not be used after `http11_tls_free`.
use rustls::client::{ClientSessionStore, Tls12ClientSessionValue, Tls13ClientSessionValue};
use rustls::pki_types::{pem::PemObject, CertificateDer, ServerName};
use rustls::{ClientConfig, ClientConnection, NamedGroup, RootCertStore};
use std::collections::VecDeque;
use std::io::{ErrorKind, Read, Write};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// The connection is of no more use. `http11_tls_error` says why.
const FAILED: isize = -1;
/// There is nothing to read until more bytes arrive.
const MORE: isize = -2;
const TICKET_LIFE: Duration = Duration::from_secs(24 * 60 * 60);
const TICKETS: usize = 8;

/// One host with one set of roots. So a session is never resumed for another.
pub struct Client {
    name: ServerName<'static>,
    config: Arc<ClientConfig>,
}

pub struct Connection {
    tls: ClientConnection,
    error: String,
    records: Records,
}

/// Where the arriving bytes stand between records (RFC 8446 section 5.1).
#[derive(Default)]
struct Records {
    head: usize,
    length: usize,
    left: usize,
}

impl Records {
    fn follow(&mut self, mut bytes: &[u8]) {
        while let Some((&first, rest)) = bytes.split_first() {
            if self.left > 0 {
                let n = self.left.min(bytes.len());
                self.left -= n;
                bytes = &bytes[n..];
                continue;
            }
            if self.head >= 3 {
                self.length = self.length << 8 | first as usize;
            }
            self.head += 1;
            if self.head == 5 {
                *self = Records { left: self.length, ..Default::default() };
            }
            bytes = rest;
        }
    }

    fn between(&self) -> bool {
        self.head == 0 && self.left == 0
    }
}

/// Sessions of one client. rustls keeps to the lifetime that the server gives, at most a week.
/// We keep to a day.
#[derive(Default, Debug)]
struct Sessions(Mutex<Kept>);

#[derive(Default, Debug)]
struct Kept {
    group: Option<NamedGroup>,
    tls12: Option<(Instant, Tls12ClientSessionValue)>,
    tls13: VecDeque<(Instant, Tls13ClientSessionValue)>,
}

impl Sessions {
    fn kept(&self) -> std::sync::MutexGuard<'_, Kept> {
        self.0.lock().unwrap_or_else(|error| error.into_inner())
    }
}

impl ClientSessionStore for Sessions {
    fn set_kx_hint(&self, _: ServerName<'static>, group: NamedGroup) {
        self.kept().group = Some(group);
    }
    fn kx_hint(&self, _: &ServerName<'_>) -> Option<NamedGroup> {
        self.kept().group
    }
    fn set_tls12_session(&self, _: ServerName<'static>, value: Tls12ClientSessionValue) {
        self.kept().tls12 = Some((Instant::now(), value));
    }
    fn tls12_session(&self, _: &ServerName<'_>) -> Option<Tls12ClientSessionValue> {
        let kept = self.kept();
        kept.tls12.as_ref().filter(|(since, _)| since.elapsed() < TICKET_LIFE).map(|(_, value)| value.clone())
    }
    fn remove_tls12_session(&self, _: &ServerName<'static>) {
        self.kept().tls12 = None;
    }
    fn insert_tls13_ticket(&self, _: ServerName<'static>, value: Tls13ClientSessionValue) {
        let mut kept = self.kept();
        if kept.tls13.len() == TICKETS {
            kept.tls13.pop_front();
        }
        kept.tls13.push_back((Instant::now(), value));
    }
    // Each ticket is used once (RFC 8446 appendix C.4).
    fn take_tls13_ticket(&self, _: &ServerName<'static>) -> Option<Tls13ClientSessionValue> {
        let (since, value) = self.kept().tls13.pop_back()?;
        (since.elapsed() < TICKET_LIFE).then_some(value)
    }
}

fn client(host: &[u8], roots: Option<&[u8]>) -> Result<Client, String> {
    let host = std::str::from_utf8(host).map_err(|_| "the host is not a name or an address")?;
    let name = ServerName::try_from(host.to_string()).map_err(|_| "the host is not a name or an address")?;
    let mut store = RootCertStore::empty();
    match roots {
        Some(pem) => {
            for one in CertificateDer::pem_slice_iter(pem) {
                let one = one.map_err(|error| format!("the roots are not PEM: {error}"))?;
                store.add(one).map_err(|error| format!("a root cannot be used: {error}"))?;
            }
        }
        // A system's store has old certificates that rustls cannot use. The others count.
        None => {
            store.add_parsable_certificates(rustls_native_certs::load_native_certs().certs);
        }
    }
    if store.is_empty() {
        return Err("there is no root to trust".into());
    }
    let mut config = ClientConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
        .with_protocol_versions(&[&rustls::version::TLS13, &rustls::version::TLS12])
        .map_err(|error| error.to_string())?
        .with_root_certificates(store)
        .with_no_client_auth();
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    config.resumption = rustls::client::Resumption::store(Arc::new(Sessions::default()));
    Ok(Client { name, config: Arc::new(config) })
}

impl Connection {
    fn fail(&mut self, error: impl ToString) -> isize {
        if self.error.is_empty() {
            self.error = error.to_string();
        }
        FAILED
    }

    fn put(&mut self, bytes: &[u8]) -> isize {
        let mut left = bytes;
        while !left.is_empty() {
            // It takes no more while plaintext waits, and none after the close message.
            match self.tls.read_tls(&mut left) {
                Ok(0) | Err(_) => break,
                Ok(_) => {}
            }
            if let Err(error) = self.tls.process_new_packets() {
                return self.fail(error);
            }
        }
        let taken = bytes.len() - left.len();
        self.records.follow(&bytes[..taken]);
        taken as isize
    }

    fn read(&mut self, out: &mut [u8]) -> isize {
        match self.tls.reader().read(out) {
            Ok(n) => n as isize,
            Err(error) if error.kind() == ErrorKind::WouldBlock => MORE,
            Err(error) => self.fail(error),
        }
    }

    fn take(&mut self, out: &mut [u8]) -> isize {
        let size = out.len();
        let mut left = out;
        while self.tls.wants_write() && !left.is_empty() {
            match self.tls.write_tls(&mut left) {
                Ok(0) => break,
                Ok(_) => {}
                Err(error) => return self.fail(error),
            }
        }
        (size - left.len()) as isize
    }
}

unsafe fn bytes<'a>(at: *const u8, n: usize) -> &'a [u8] {
    if n == 0 { &[] } else { std::slice::from_raw_parts(at, n) }
}

unsafe fn room<'a>(at: *mut u8, n: usize) -> &'a mut [u8] {
    if n == 0 { &mut [] } else { std::slice::from_raw_parts_mut(at, n) }
}

fn tell(text: &str, out: &mut [u8]) -> isize {
    let n = text.len().min(out.len());
    out[..n].copy_from_slice(&text.as_bytes()[..n]);
    n as isize
}

// A panic must not cross into another language. The connection is then lost, not the process.
unsafe fn with(connection: *mut Connection, run: impl FnOnce(&mut Connection) -> isize) -> isize {
    let connection = &mut *connection;
    if !connection.error.is_empty() {
        return FAILED;
    }
    match catch_unwind(AssertUnwindSafe(|| run(connection))) {
        Ok(result) => result,
        Err(_) => connection.fail("the TLS library panicked"),
    }
}

/// Settings for one host, or null with the reason in `error`. Without `roots` the system's count.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_client(
    host: *const u8, host_size: usize, roots: *const u8, roots_size: usize, error: *mut u8, error_size: usize, error_used: *mut usize,
) -> *mut Client {
    let (host, roots) = (bytes(host, host_size), (!roots.is_null()).then(|| bytes(roots, roots_size)));
    let reason = match catch_unwind(|| client(host, roots)) {
        Ok(Ok(client)) => return Box::into_raw(Box::new(client)),
        Ok(Err(reason)) => reason,
        Err(_) => "the TLS library panicked".into(),
    };
    *error_used = tell(&reason, room(error, error_size)) as usize;
    std::ptr::null_mut()
}

/// Connections that it made may live on.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_client_free(client: *mut Client) {
    if !client.is_null() {
        let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(client))));
    }
}

/// A new connection, or null.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_connect(client: *const Client) -> *mut Connection {
    let client = &*client;
    match catch_unwind(AssertUnwindSafe(|| ClientConnection::new(client.config.clone(), client.name.clone()))) {
        Ok(Ok(tls)) => Box::into_raw(Box::new(Connection { tls, error: String::new(), records: Records::default() })),
        _ => std::ptr::null_mut(),
    }
}

/// Take bytes that arrived. The result says how many. It leaves some while plaintext waits.
/// After a failure there may be an alert to send, so `http11_tls_take` still works.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_put(connection: *mut Connection, at: *const u8, n: usize) -> isize {
    with(connection, |c| c.put(bytes(at, n)))
}

/// Read plaintext. 0 means that the peer's close message came, and MORE that bytes are needed.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_read(connection: *mut Connection, at: *mut u8, n: usize) -> isize {
    with(connection, |c| c.read(room(at, n)))
}

/// Encrypt plaintext. The result says how much was taken.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_write(connection: *mut Connection, at: *const u8, n: usize) -> isize {
    with(connection, |c| match c.tls.writer().write(bytes(at, n)) {
        Ok(taken) => taken as isize,
        Err(error) => c.fail(error),
    })
}

/// Give the bytes to send. 0 means that there are none.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_take(connection: *mut Connection, at: *mut u8, n: usize) -> isize {
    let connection = &mut *connection;
    catch_unwind(AssertUnwindSafe(|| connection.take(room(at, n)))).unwrap_or(FAILED)
}

/// 1 until both sides have finished the handshake.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_shaking(connection: *mut Connection) -> isize {
    with(connection, |c| c.tls.is_handshaking() as isize)
}

/// 1 if nothing waits: no plaintext, no close message and no part of a record. A ticket is nothing.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_quiet(connection: *mut Connection) -> isize {
    with(connection, |c| {
        let mut one = [0; 1];
        (c.records.between() && c.read(&mut one) == MORE) as isize
    })
}

/// Say that we send no more. The message is then among the bytes to send.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_close(connection: *mut Connection) -> isize {
    with(connection, |c| {
        c.tls.send_close_notify();
        0
    })
}

/// Why the connection failed.
///
/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_error(connection: *const Connection, at: *mut u8, n: usize) -> isize {
    tell(&(*connection).error, room(at, n))
}

/// # Safety
/// As for the whole library.
#[no_mangle]
pub unsafe extern "C" fn http11_tls_free(connection: *mut Connection) {
    if !connection.is_null() {
        let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(connection))));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn records_are_followed_across_every_cut() {
        let bytes = [23, 3, 3, 0, 2, 9, 9, 22, 3, 3, 1, 0].iter().copied().chain([7; 256]).chain([21, 3, 3, 0, 0]).collect::<Vec<u8>>();
        let ends = [0, 7, 12 + 256, bytes.len()];
        for cut in 0..=bytes.len() {
            let mut records = Records::default();
            records.follow(&bytes[..cut]);
            assert_eq!(records.between(), ends.contains(&cut), "{cut}");
            records.follow(&bytes[cut..]);
            assert!(records.between());
        }
    }

    #[test]
    fn a_client_needs_a_name_and_a_root() {
        for (host, roots, wanted) in [("no name", None, "not a name"), ("origin.test", Some(&b""[..]), "no root"), ("origin.test", Some(&b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"[..]), "cannot be used")] {
            let error = client(host.as_bytes(), roots).err().unwrap();
            assert!(error.contains(wanted), "{error}");
        }
    }
}
