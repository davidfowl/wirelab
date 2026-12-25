"""Cross-language acceptance tests for the task board and job monitor."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import os
from pathlib import Path
import socket
import subprocess
from threading import Barrier
import time

ROOT = Path(__file__).resolve().parents[2]
HOSTS = {
    "csharp": ["dotnet", "examples/apps/csharp/bin/Release/net11.0/Apps.dll"],
    "blood": ["examples/apps/blood/bin/apps"],
    "rattle": [os.environ.get("RATTLE_APPS", "src/rattle/bazel-bin/apps")],
}
TIMEOUT = 6


def connection(port):
    return HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)


@contextmanager
def server(command):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    with subprocess.Popen([*command, str(port)], cwd=ROOT) as child:
        try:
            deadline = time.monotonic() + TIMEOUT
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    with closing(connection(port)) as peer:
                        peer.connect()
                    break
                except ConnectionRefusedError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.02)
            else:
                raise RuntimeError(f"listener failed to start: {child.poll()}")
            yield port, child.pid
            if child.poll() is not None:
                raise RuntimeError(f"server exited during checks: {child.returncode}")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()


@contextmanager
def host(command):
    with server(command) as (port, _):
        yield port


def request(peer, method, path, status, body=None, **headers):
    peer.request(method, path, body=body, headers={k.replace('_', '-'): v for k, v in headers.items()})
    with peer.getresponse() as response:
        data = response.read()
        if status is not None and response.status != status:
            raise AssertionError((method, path, status, response.status, data[:100]))
        return response.status, response.headers, data


class LostUpdate(AssertionError):
    def __init__(self, updates):
        self.updates = updates
        super().__init__(f"lost update: {updates}")


def board(port):
    path = "/tasks/1"
    with closing(connection(port)) as peer:
        request(peer, "GET", path, 404)
        _, first, _ = request(peer, "PUT", path, 428, b"unconditional")
        assert first["Cache-Control"] == "no-store"
        _, headers, _ = request(peer, "PUT", path, 201, b"draft", If_None_Match="*")
        original = headers["ETag"]
        assert original and original.startswith('"') and original.endswith('"')
        request(peer, "PUT", path, 412, b"duplicate", If_None_Match="*")
        request(peer, "PUT", path, 400, b"no wildcard replacement", If_Match="*")
        request(peer, "PUT", path, 400, b"two conditions", If_Match=original, If_None_Match="*")
        for unsupported in (b'W/"1"', b'"1", "2"', b'"\x80"'):
            request(peer, "GET", path, 400, If_None_Match=unsupported)
        _, head, data = request(peer, "HEAD", path, 200)
        assert data == b"" and head["ETag"] == original and head["Content-Length"] == "5"
        _, cached, data = request(peer, "GET", path, 304, If_None_Match=original)
        assert not data and cached["ETag"] == original

        # Race on separate TCP connections. Both clients saw the same ETag.
        start = Barrier(2, timeout=TIMEOUT)
        def save(text):
            with closing(connection(port)) as editor:
                editor.connect()
                start.wait()
                status, result, _ = request(editor, "PUT", path, None, text, If_Match=original)
                return status, text, result["ETag"]

        with ThreadPoolExecutor(2) as pool:
            updates = sorted(pool.map(save, (b"ship it", b"hold it")))
        if [s for s, _, _ in updates] != [204, 412]:
            raise LostUpdate(updates)
        _, winner, tag = updates[0]
        _, current, data = request(peer, "GET", path, 200, If_None_Match=original)
        assert data == winner and tag and tag != original and current["ETag"] == tag
        request(peer, "DELETE", path, 412, If_Match=original)
        # Fetching the winning version lets the other editor retry.
        _, retry, _ = request(peer, "PUT", path, 204, b"merged", If_Match=current["ETag"])
        assert retry["ETag"] and retry["ETag"] != tag
        request(peer, "DELETE", path, 204, If_Match=retry["ETag"])
        request(peer, "GET", path, 404)
        _, created, _ = request(peer, "PUT", path, 201, b"again", If_None_Match="*")
        assert created["ETag"] not in (None, original, tag, retry["ETag"])
        request(peer, "PUT", path, 412, b"stale", If_Match=tag)
        request(peer, "PUT", "/tasks/2", 413, b"x" * 1025, If_None_Match="*")
        request(peer, "PUT", "/tasks/2", 201, b"x" * 1024, If_None_Match="*")
        # An iterable body makes the reference client use chunked framing.
        request(peer, "PUT", "/tasks/3", 413, [b"x" * 1024, b"y"], If_None_Match="*")
        request(peer, "PUT", "/tasks/3", 201, [b"x" * 1023, b"y"], If_None_Match="*")
        request(peer, "GET", "/tasks/10", 404)
        _, fields, _ = request(peer, "POST", path, 405)
        assert "PUT" in fields["Allow"]


def snapshot(port, expected):
    with closing(connection(port)) as peer:
        _, _, data = request(peer, "GET", "/jobs", 200)
        assert data == expected + b"\n", (expected, data)


@contextmanager
def observer(port):
    with closing(connection(port)) as peer:
        peer.request("GET", "/jobs/events")
        with peer.getresponse() as stream:
            assert stream.status == 200 and stream.chunked
            assert stream.getheader("Content-Type", "").startswith("text/event-stream")
            yield stream


def event(stream, expected):
    pair = stream.readline(128) + stream.readline(128)
    assert pair == b"data: " + expected + b"\n\n", (expected, pair)


def await_admission(port):
    # A 100 grants permission to send data. The application may
    # still be waiting to run when another connection reads status.
    deadline = time.monotonic() + TIMEOUT
    with closing(connection(port)) as watch:
        while request(watch, "GET", "/jobs", 200)[2] != b"running 0\n":
            if time.monotonic() >= deadline:
                raise TimeoutError("job did not start")
            time.sleep(.02)


def upload(port, chunked, abort):
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as wire:
        framing = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: 8"
        peer.sendall(b"POST /jobs HTTP/1.1\r\nHost: local\r\nExpect: 100-continue\r\n" + framing + b"\r\n\r\n")
        assert wire.readline() == b"HTTP/1.1 100 Continue\r\n" and wire.readline() == b"\r\n"
        # First record crosses a delivery boundary. Read the live event
        # before supplying the rest, so buffering the whole job cannot pass.
        peer.sendall(b"2\r\non\r\n" if chunked else b"on")
        await_admission(port)
        with observer(port) as events:
            event(events, b"running 0")
            with observer(port) as detached:
                event(detached, b"running 0")
            peer.sendall(b"3\r\ne\nt\r\n" if chunked else b"e\nt")
            event(events, b"running 1")
            snapshot(port, b"running 1")
            with closing(connection(port)) as rival:
                request(rival, "POST", "/jobs", 409, b"busy\n")
                assert request(rival, "GET", "/tasks/1", 200)[2] == b"again"
            if abort:
                peer.shutdown(socket.SHUT_WR)
                event(events, b"aborted 1")
                assert events.read() == b""
                snapshot(port, b"aborted 1")
                return
            if chunked:
                peer.sendall(b"3\r\nwo\n\r\n0\r\n")
                event(events, b"running 2")
                snapshot(port, b"running 2")
                peer.sendall(b"\r\n")
            else:
                peer.sendall(b"wo\n")
            # Fixed input may publish the second LF and completion together.
            line = events.readline(128)
            if line == b"data: running 2\n":
                assert events.readline(128) == b"\n"
                event(events, b"done 2")
            else:
                assert line == b"data: done 2\n" and events.readline(128) == b"\n", line
            assert events.read() == b""
            # Pipeline a snapshot on the original upload socket.
            peer.sendall(b"GET /jobs HTTP/1.1\r\nHost: local\r\nConnection: close\r\n\r\n")
            for _ in range(2):
                status = wire.readline(128)
                assert status.startswith(b"HTTP/1.1 200 "), status
                fields = []
                while (line := wire.readline(1024)) != b"\r\n":
                    assert line and len(fields) < 100
                    fields.append(line.lower())
                assert b"content-length: 7\r\n" in fields, fields
                assert wire.read(7) == b"done 2\n"
            assert wire.read() == b""


def paused_observer(port):
    # A reader that has stopped consuming the stream cannot own the job.
    # Use the entire request allowance, with more records than fit in
    # the producer's read buffer. Only the latest count needs retaining.
    block = b"x\n" * 4096
    size = 1 << 20
    with closing(connection(port)) as producer:
        producer.putrequest("POST", "/jobs")
        producer.putheader("Content-Length", str(size))
        producer.endheaders()
        await_admission(port)
        with observer(port) as paused:
            event(paused, b"running 0")
            for _ in range(size // len(block)):
                producer.send(block)
            with producer.getresponse() as result:
                assert result.status == 200 and result.read() == b"done 524288\n"
            snapshot(port, b"done 524288")
            # The observer resumes late. Updates may have coalesced.
            last = 0
            while (line := paused.readline(128)) != b"data: done 524288\n":
                assert line.startswith(b"data: running ") and line.endswith(b"\n"), line
                count = int(line.split()[-1])
                assert last <= count <= 524288 and paused.readline(128) == b"\n"
                last = count
            assert paused.readline(128) == b"\n" and paused.read() == b""
        producer.request("POST", "/jobs", headers={"Content-Length": str(size + 1)})
        with producer.getresponse() as refused:
            assert refused.status == 413, refused.status
        snapshot(port, b"done 524288")


def jobs(port):
    snapshot(port, b"idle 0")
    for chunked in (False, True):
        upload(port, chunked, abort=True)
        upload(port, chunked, abort=False)
    paused_observer(port)


def check(command):
    with host(command) as port:
        board(port)
        print("  task board passed concurrent saves, conditional reads, deletion and recreation", flush=True)
        jobs(port)
        print("  job monitor passed live progress, aborted uploads, recovery and reuse", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("servers", nargs="*", metavar="SERVER", help=", ".join(HOSTS))
    args = parser.parse_args()
    if not __debug__ or set(args.servers) - HOSTS.keys():
        parser.error("enable assertions and choose only " + ", ".join(HOSTS))
    for name in args.servers or HOSTS:
        print(name, flush=True)
        check(HOSTS[name])
