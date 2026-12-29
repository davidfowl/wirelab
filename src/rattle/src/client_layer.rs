//! What an async pool puts between itself and a socket, such as TLS. See spec/TLS.md.
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpStream};

/// Starts the layer on each new connection. The pool's only thread calls it.
pub trait ClientLayer: Send {
    /// `host` is in lower case and an IPv6 address has no brackets. The socket is connected and
    /// does not block. It closes with what this returns, or if this fails.
    fn start(&self, host: &str, socket: TcpStream) -> io::Result<Box<dyn LayeredSocket>>;
}

pub enum LayerState { Open, NeedsRead, NeedsWrite }

/// One connection. Nothing here may wait: a call that would have to returns `WouldBlock`. A read
/// says so only if the socket has no more, because the pool hears only of new bytes. If it took
/// bytes without content it returns `Interrupted`, and is asked again after other connections had
/// their turn. After a write that would block the pool offers the same bytes again. A read of 0
/// bytes is an end that the peer meant. A cut is an error.
pub trait LayeredSocket: Read + Write + Send {
    /// Called until it is `Open`, or the limit for connecting ends it. No request is sent before.
    fn shake(&mut self) -> io::Result<LayerState>;
    /// Whether the peer has sent nothing since the last reply that is for a request.
    fn quiet(&mut self) -> io::Result<bool>;
    /// No more is written. Reading goes on.
    fn finish(&mut self);
}

pub(crate) enum Wire { Plain(TcpStream), Layered(Box<dyn LayeredSocket>) }

impl Wire {
    pub(crate) fn plain(&self) -> bool { matches!(self, Self::Plain(_)) }

    pub(crate) fn quiet(&mut self) -> bool {
        match self {
            Self::Plain(socket) => matches!(crate::shutdown::unread(socket, 0), Ok(false)),
            Self::Layered(socket) => matches!(socket.quiet(), Ok(true)),
        }
    }

    pub(crate) fn finish(&mut self) {
        match self {
            Self::Plain(socket) => { let _ = socket.shutdown(Shutdown::Write); }
            Self::Layered(socket) => socket.finish(),
        }
    }

    pub(crate) fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        match self { Self::Plain(socket) => socket.read(dst), Self::Layered(socket) => socket.read(dst) }
    }

    pub(crate) fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        match self { Self::Plain(socket) => socket.write(bytes), Self::Layered(socket) => socket.write(bytes) }
    }
}
