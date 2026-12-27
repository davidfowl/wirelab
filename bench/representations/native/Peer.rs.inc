// One finite transport per process. Only the public protocol parses the image.
use http11::{ServerProtocol, ServerTransport, TimedRead};
use std::io::{self, Read, Write};
use std::time::Duration;

struct Peer<'a> {
    input: &'a [u8],
    output: &'a mut Vec<u8>,
    width: usize,
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let n = self.width.min(dst.len()).min(self.input.len());
        dst[..n].copy_from_slice(&self.input[..n]);
        self.input = &self.input[n..];
        Ok(n)
    }
}

impl Write for Peer<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.output.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl TimedRead for Peer<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

fn inspect(endpoints: &Endpoints, options: ServerOptions) -> io::Result<()> {
    let width: usize = std::env::args().nth(1).ok_or(io::ErrorKind::InvalidInput)?
        .parse().map_err(|_| io::ErrorKind::InvalidInput)?;
    if width == 0 { return Err(io::ErrorKind::InvalidInput.into()); }
    let mut input = Vec::new();
    io::stdin().read_to_end(&mut input)?;
    let mut output = Vec::new();
    let peer = Peer { input: &input, output: &mut output, width };
    ServerProtocol::new(options)?.serve_transport_endpoints(peer, endpoints)
        .ok_or(io::ErrorKind::InvalidData)?;
    io::stdout().write_all(&output)
}
