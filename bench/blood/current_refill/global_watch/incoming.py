"""Skip speculative request construction on the empty read after a reply."""
from ..switch_build import change


def defer_request(src):
    source = """        let req = Incoming {
            capture: .Message,
            max_body: options.max_body_bytes,
            close: i + 1 == options.max_requests,
            trailers: std.bytes.Bytes.new(),
            host: std.bytes.Bytes.new(),
        }
"""
    begin = "        // RFC 9112 §9.5 leaves the duration to us."
    ready = "            if next != .Request { return }\n        }\n"
    src = change(src, source + begin, begin)
    return change(src, ready, ready + source)
