//! safe.rs as Rattle sees it. Its types are opaque, so no Rattle code has a pointer that could
//! be wrong. A contract of foreign code is an axiom, and these have none beyond memory safety.
#[rust_path = "http11_tls_safe"]
extern "Rust" {
    pub type Client: Drop + Send + Sync;
    pub type Connection: Drop + Send;

    pub fn more() -> isize;
    pub fn client(host: &str, own: bool, roots: &[u8]) -> Client;
    pub fn client_error(client: &Client) -> &[u8];
    pub fn connection(client: &Client, host: &str) -> Connection;
    pub fn good(it: &Connection) -> bool;
    pub fn put(it: &mut Connection, bytes: &[u8]) -> isize;
    pub fn read(it: &mut Connection, room: &mut [u8]) -> isize;
    pub fn write(it: &mut Connection, bytes: &[u8]) -> isize;
    pub fn take(it: &mut Connection, room: &mut [u8]) -> isize;
    pub fn shaking(it: &Connection) -> isize;
    pub fn quiet(it: &mut Connection) -> bool;
    pub fn close(it: &mut Connection);
    pub fn error(it: &Connection, room: &mut [u8]) -> isize;
}
