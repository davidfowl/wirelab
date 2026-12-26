"""Measure the residual request budget before decoding, during output and after EOF."""
import argparse
from hashlib import sha256
from http.client import parse_headers
from importlib import import_module
import json
from pathlib import Path
import tempfile

from tests.interop import server
from tests.library.admission import CLOSE, GRANT, compete, connection, paused_writer
from tests.library.consumers import request, response
from tests.library.handlers import APPS

CONTINUE = b"HTTP/1.1 100 Continue\r\n"
CHUNKS = b"Transfer-Encoding: chunked\r\n"


def head(path, size):
    framing = CHUNKS if size is None else b"Content-Length: %d\r\n" % size
    return request(b"POST", path, framing + GRANT + CLOSE)


def grant(reader):
    assert reader.readline() == CONTINUE
    assert reader.readline() == b"\r\n"


def try_body(address, size):
    with connection(address) as (peer, reader):
        peer.sendall(head(b"/ok", size))
        line = reader.readline()
        if line == CONTINUE:
            assert reader.readline() == b"\r\n"
            body = b"x" * size
            peer.sendall(body)
            fields = response(reader, 200, body)
            status = 100
        else:
            assert line.startswith(b"HTTP/1.1 503 "), line
            fields = parse_headers(reader)
            assert fields.get_all("Content-Length") == ["0"] and "Transfer-Encoding" not in fields
            status = 503
        assert fields["Connection"].lower() == "close" and reader.read(1) == b""
        return status


def schedule(address, chunked, fail):
    with connection(address) as (peer, reader):
        peer.sendall(head(b"/hold-fail" if fail else b"/hold", None if chunked else 3))
        grant(reader)
        before = [try_body(address, n) for n in (1, 2)]
        peer.sendall(b"1\r\na\r\n2\r\nbc\r\n0\r\n\r\n" if chunked else b"abc")
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        fields = parse_headers(reader)
        assert fields.get_all("Content-Length") == ["3"] and "Transfer-Encoding" not in fields
        assert reader.read(1) == b"a"
        during = [try_body(address, n) for n in (1, 2)]
        with connection(address) as (other, result):
            other.sendall(request(b"GET", b"/release", CLOSE))
            response(result, 200, b"")
            assert result.read(1) == b""
        assert reader.read() == (b"" if fail else b"bc")
    # Check both sides of the restored bound. A lone success misses a double refund.
    with connection(address) as (peer, reader):
        peer.sendall(head(b"/ok", 4))
        grant(reader)
        extra = try_body(address, 1)
        peer.sendall(b"wxyz")
        response(reader, 200, b"wxyz")
        assert reader.read(1) == b""
    return dict(chunked=chunked, fail=fail, before=before, during=during, extra=extra)


def check(rows, refund):
    expected = []
    for chunked in (False, True):
        for fail in (False, True):
            free = 4 - (4 if chunked else 3)
            after = free + int(refund and chunked)
            expected.append(dict(chunked=chunked, fail=fail,
                                 before=[100 if n <= free else 503 for n in (1, 2)],
                                 during=[100 if n <= after else 503 for n in (1, 2)], extra=503))
    if json.dumps(rows, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"unexpected admission history: {rows!r}")


def measure(name, refund):
    adapter = import_module(f"tests.server.admission.short_chunks.{name}")
    with tempfile.TemporaryDirectory() as folder:
        cmd = adapter.build(Path(folder), refund)
        binary = Path(cmd[-1])
        files = [binary]
        if name == "csharp":
            files.append(binary.with_name("Http11.dll"))
        hashes = {f.name: sha256(f.read_bytes()).hexdigest() for f in files}
        port = APPS[name][1]
        with server(cmd + [str(port)], port):
            address = ("127.0.0.1", port)
            for _ in range(32):
                compete(address)
            paused_writer(address)
            rows = [schedule(address, chunked, fail)
                    for chunked in (False, True) for fail in (False, True)]
        if hashes != {f.name: sha256(f.read_bytes()).hexdigest() for f in files}:
            raise ValueError("adapter changed during the run")
        return dict(adapter=name, refund=refund, hashes=hashes, rows=rows)


def replay(name, path, reference=None):
    baseline, mutant = map(json.loads, path.read_text().splitlines())
    for refund, record in enumerate((baseline, mutant)):
        if record["adapter"] != name or record["refund"] is not bool(refund):
            raise ValueError("wrong adapter or variant order")
        check(record["rows"], bool(refund))
        keys = {"csharp": {"Checks.dll", "Http11.dll"}, "blood": {"checks"}, "rattle": {"handler_checks"}}
        if set(record["hashes"]) != keys[name]:
            raise ValueError("missing build identity")
        for digest in record["hashes"].values():
            if len(digest) != 64 or bytes.fromhex(digest).hex() != digest:
                raise ValueError("invalid hash")
    for key, digest in baseline["hashes"].items():
        if (digest == mutant["hashes"][key]) != (key == "Checks.dll"):
            raise ValueError(f"unexpected build identity for {key}")
    if reference is not None:
        # Passing controls alone cannot bind the two observations to a
        # particular pair of builds. Compare to a separately saved run.
        recorded = list(map(json.loads, reference.read_text().splitlines()))
        if recorded != [baseline, mutant]:
            raise ValueError("capture differs from the reference builds")
    print(name, "verified both histories including producer failure")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["csharp", "blood", "rattle"])
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--keep", type=Path)
    commands.add_argument("--replay", type=Path)
    parser.add_argument("--reference", type=Path, help="also match the exact previously recorded builds")
    args = parser.parse_args()
    if args.replay:
        return replay(args.name, args.replay, args.reference)
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    with args.keep.open("x") as output:
        for refund in (False, True):
            record = measure(args.name, refund)
            print(json.dumps(record), file=output, flush=True)
            check(record["rows"], refund)
            print(args.name, "early refund detected" if refund else "full reservation retained", flush=True)
    replay(args.name, args.keep, args.reference)


if __name__ == "__main__":
    main()
