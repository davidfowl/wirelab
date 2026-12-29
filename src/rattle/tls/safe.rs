//! src/tls as safe Rust, for a Rattle program. Rattle holds these types and never sees a pointer.
//! rustc compiles this, so no proof covers it.
use std::ffi::c_void;
use std::ptr::{null, null_mut};

unsafe extern "C" {
    fn http11_tls_client(host: *const u8, host_size: usize, roots: *const u8, roots_size: usize, error: *mut u8, error_size: usize, used: *mut usize) -> *mut c_void;
    fn http11_tls_client_free(client: *mut c_void);
    fn http11_tls_connect(client: *const c_void) -> *mut c_void;
    fn http11_tls_connect_to(client: *const c_void, host: *const u8, host_size: usize) -> *mut c_void;
    fn http11_tls_put(connection: *mut c_void, bytes: *const u8, size: usize) -> isize;
    fn http11_tls_read(connection: *mut c_void, room: *mut u8, size: usize) -> isize;
    fn http11_tls_write(connection: *mut c_void, bytes: *const u8, size: usize) -> isize;
    fn http11_tls_take(connection: *mut c_void, room: *mut u8, size: usize) -> isize;
    fn http11_tls_shaking(connection: *const c_void) -> isize;
    fn http11_tls_quiet(connection: *mut c_void) -> isize;
    fn http11_tls_close(connection: *mut c_void) -> isize;
    fn http11_tls_error(connection: *const c_void, room: *mut u8, size: usize) -> isize;
    fn http11_tls_free(connection: *mut c_void);
}

/// What `read` says if it needs more bytes. Any other negative number is a failure.
pub fn more() -> isize { -2 }

/// Null if it could not be made, and then `error` says why.
pub struct Client { at: *mut c_void, error: Vec<u8> }
/// Null if the host is not a name or an address. Then every call fails.
pub struct Connection(*mut c_void);

// SAFETY: a client changes only its sessions, which have a lock. A connection has one caller at a
// time, since every function that changes one takes a &mut.
unsafe impl Send for Client {}
unsafe impl Sync for Client {}
unsafe impl Send for Connection {}

impl Drop for Client {
    // SAFETY: it came from the library, and this is its end.
    fn drop(&mut self) { if !self.at.is_null() { unsafe { http11_tls_client_free(self.at) } } }
}

impl Drop for Connection {
    // SAFETY: as above.
    fn drop(&mut self) { if good(self) { unsafe { http11_tls_free(self.0) } } }
}

// SAFETY of every call below: a pointer comes from a reference or a slice, goes with its length and
// lives for the call, and the library keeps none. A client or connection is live until its drop.

/// For one host, or for many if `host` is empty. Without `own` the system's roots count.
pub fn client(host: &str, own: bool, roots: &[u8]) -> Client {
    let (mut error, mut used) = (vec![0; 400], 0);
    let host_at = if host.is_empty() { null() } else { host.as_ptr() };
    let roots_at = if own { roots.as_ptr() } else { null() };
    let at = unsafe { http11_tls_client(host_at, host.len(), roots_at, roots.len(), error.as_mut_ptr(), error.len(), &mut used) };
    error.truncate(used);
    Client { at, error }
}

/// Why there is no client. Empty if there is one.
pub fn client_error(client: &Client) -> &[u8] { &client.error }

/// To the client's own host if `host` is empty.
pub fn connection(client: &Client, host: &str) -> Connection {
    if client.at.is_null() { return Connection(null_mut()); }
    if host.is_empty() { return Connection(unsafe { http11_tls_connect(client.at) }); }
    Connection(unsafe { http11_tls_connect_to(client.at, host.as_ptr(), host.len()) })
}

pub fn good(it: &Connection) -> bool { !it.0.is_null() }

pub fn put(it: &mut Connection, bytes: &[u8]) -> isize {
    if good(it) { unsafe { http11_tls_put(it.0, bytes.as_ptr(), bytes.len()) } } else { -1 }
}

pub fn read(it: &mut Connection, room: &mut [u8]) -> isize {
    if good(it) { unsafe { http11_tls_read(it.0, room.as_mut_ptr(), room.len()) } } else { -1 }
}

pub fn write(it: &mut Connection, bytes: &[u8]) -> isize {
    if good(it) { unsafe { http11_tls_write(it.0, bytes.as_ptr(), bytes.len()) } } else { -1 }
}

pub fn take(it: &mut Connection, room: &mut [u8]) -> isize {
    if good(it) { unsafe { http11_tls_take(it.0, room.as_mut_ptr(), room.len()) } } else { -1 }
}

pub fn shaking(it: &Connection) -> isize { if good(it) { unsafe { http11_tls_shaking(it.0) } } else { -1 } }

/// Whether the peer has said nothing that nobody read, not even half a record.
pub fn quiet(it: &mut Connection) -> bool { good(it) && unsafe { http11_tls_quiet(it.0) } == 1 }

/// Let `take` give the close message.
pub fn close(it: &mut Connection) { if good(it) { unsafe { http11_tls_close(it.0); } } }

pub fn error(it: &Connection, room: &mut [u8]) -> isize {
    if good(it) { unsafe { http11_tls_error(it.0, room.as_mut_ptr(), room.len()) } } else { 0 }
}
