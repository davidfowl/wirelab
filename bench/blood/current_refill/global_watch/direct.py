"""Isolate nonblocking TCP head reads in the native Linux adapter."""
from ..switch_build import change


def direct(src):
    old = "        match (arrived(peer, mut rx)?) {"
    if src.count(old) != 2:
        raise ValueError("await_head and collect_body expected")
    return src.replace(old, "        match (head_read(peer, mut rx)?) {", 1) + """

// Only for the disposable Linux TCP store. The accepting watch owns
// O_NONBLOCK throughout. Hosted and simulated transports are excluded.
priv fn head_read(peer: std.os.Fd, mut rx: std.bytes.Bytes) -> Option<Next> fails { std.sys.IoError } {
    provide { std.os.Libc } {
        loop {
            match (try rx.read_from_fd_upto(peer, IO_BLOCK_BYTES)) {
                .Ok(n) => return .Some(if n == 0 { .End } else { .Request }),
                .Err(error) => {
                    if error.code == std.os.EAGAIN { return .None }
                    if error.code != std.os.EINTR { fail std.sys.io_of(error.code, "") }
                },
            }
        }
    }
}
"""
