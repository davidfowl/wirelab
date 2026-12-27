"""Check the two Store builds against the late-input cases in tests.library.teardown."""
import argparse
from pathlib import Path
import select
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from tests.interop import server
from tests.server.admission.probe import instrument
from tests.library.consumers import request, response
from tests.library.isolation import CLOSE, finish
from .build import ARMS

FINAL = request(b"GET", b"/control/links", CLOSE)
PUT = request(b"PUT", b"/late", b"Content-Length: 32768\r\n") + bytes(range(256)) * 128


def held_slot(address):
    # Read FIN but hold our write side open. The only slot must still be
    # draining until we send EOF or reach its original 100 ms deadline.
    with socket.create_connection(address, 5) as first, first.makefile("rb") as reply:
        start = monotonic()
        first.sendall(FINAL)
        finish(reply, b"abc")
        with socket.create_connection(address, 5) as second, second.makefile("rb") as reader:
            second.sendall(FINAL)
            ready, _, _ = select.select([second], [], [], .025)
            if ready:
                finish(reader, b"abc")
            if monotonic() - start >= .100:
                raise TimeoutError("inconclusive, observation crossed the drain budget")
            if ready:
                raise EarlyReply("the second GET completed while the first should still be draining")
            first.shutdown(socket.SHUT_WR)
            finish(reader, b"abc")


class EarlyReply(Exception):
    pass


def check(dll, *, barrier_only=False):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        address = reserve.getsockname()
    port = address[1]
    # One slot makes a fresh reply depend on the previous teardown finishing.
    with server(["dotnet", str(dll), str(port), "1"], port):
        for tail in ((b"",) if barrier_only else (b"", FINAL, PUT, bytes(1 << 20))):
            for _ in range(4):
                with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
                    peer.sendall(FINAL + tail)
                    finish(reader, b"abc")

        held_slot(address)
        if barrier_only:
            return

        # Keep sending after FIN. Progress must not renew the 100 ms drain.
        with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
            peer.sendall(FINAL)
            finish(reader, b"abc")
            block = bytes(65536)
            start = monotonic()
            try:
                while monotonic() - start < 2:
                    peer.sendall(block)
            except (BrokenPipeError, ConnectionResetError):
                pass
            assert monotonic() - start < 2, "sender outlived teardown allowance"

        # EOF alone cannot show that the pipelined PUT was ignored.
        with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"GET", b"/late", CLOSE))
            assert response(reader, 404, b"")["Connection"].lower() == "close"
            assert reader.read(1) == b""


def control(root):
    with TemporaryDirectory() as tmp:
        broken = Path(tmp) / "copy"
        shutil.copytree(root / "split", broken, ignore=shutil.ignore_patterns("bin", "obj", "jit", "active"))
        instrument(broken / "src/csharp/Server.cs", [
            ("await DrainAfterSendAsync(stream, settings, abort);", "_ = DrainAfterSendAsync(stream, settings, abort);")
        ])
        subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                        "--disable-build-servers", "-o", broken / "jit"], cwd=broken, check=True)
        try:
            check(broken / "jit/Store.dll", barrier_only=True)
        except EarlyReply:
            print("Caught the missing await at the single-slot barrier")
            return
        raise ValueError("missed the discarded drain")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    if not __debug__:
        parser.error("run with assertions enabled")
    root = parser.parse_args().root.resolve()
    for arm in ARMS:
        check(root / arm / "jit/Store.dll")
        print(arm, "16 clean closes, continuous sender cut off, fresh GET found no late PUT", flush=True)
    control(root)
