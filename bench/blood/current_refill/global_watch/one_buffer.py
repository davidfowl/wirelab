"""Use the single-buffer transport only where both trailing slices are empty."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import armed_pressure, build
from ..check_window import boundary
from ..switch_build import change


def specialize(src):
    # Derive both loops from the same pinned implementation, including
    # the two WouldBlock paths and partial-write resume accounting.
    fn = boundary.function(src, "deliver")
    fn = change(fn, "priv fn deliver(", "priv fn deliver_buffer(")
    fn = change(fn, "first: [u8], body: [u8], tail: [u8]", "buffer: std.bytes.Bytes")
    fn = change(fn, "let total = first.len + body.len + tail.len", "let total = buffer.len()")
    return change(fn, """        let result = if sent < first.len { try std.sys.Net.send_vectored2(peer, first[sent..first.len], body) }
            else if sent < first.len + body.len { try std.sys.Net.send_vectored2(peer, body[sent-first.len..body.len], tail) }
            else { try std.sys.Net.send_vectored2(peer, tail[sent-first.len-body.len..tail.len], b"") }""",
                  "        let result = try std.sys.Net.send_from(peer, buffer, sent)")


def application(src):
    direct = 'deliver(peer, tx.view_of(), b"", b"", mut sent,'
    if src.count(direct) != 2:
        raise ValueError("expected buffered reply and final refusal")
    src = src.replace(direct, "deliver_buffer(peer, tx, mut sent,")
    return change(src, 'deliver(peer, rest.first.view_of(), b"", b"", mut sent,',
                  "deliver_buffer(peer, rest.first, mut sent,")


def split_last(fn):
    # Positive control for the tracer. Called only while sent < total.
    return change(fn, "        let result = try std.sys.Net.send_from(peer, buffer, sent)",
                  """        let bytes = buffer.view_of()
        let cut = total - 1
        let result = if sent < cut {
            try std.sys.Net.send_vectored2(peer, bytes[sent..cut], bytes[cut..total])
        } else { try std.sys.Net.send_from(peer, buffer, sent) }""")


def compile_host(binary, store=False, control=False):
    candidate = build.candidate
    with TemporaryDirectory() as tmp:
        def transform(src, first):
            root = Path(tmp) / "src/blood"
            app, idle = root / "application.blood", root / "idle.blood"
            app.write_text(application(app.read_text()))
            text = idle.read_text()
            loop = specialize(text)
            idle.write_text(text + "\n" + (split_last(loop) if control else loop) + "\n")
            return candidate(src, first)

        with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", transform):
            armed_pressure.compile_host(binary, store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    parser.add_argument("--control", action="store_true")
    compile_host(**vars(parser.parse_args()))
