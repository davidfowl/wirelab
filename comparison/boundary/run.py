"""Compare valid HTTP/1.1 body delivery and reuse on local production HTTP engines."""
import argparse
import http.client
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from comparison.boundary.histories import histories
from tests.interop import server
from tests.library.boundaries import BODY, MARKER, note_cases
from tests.library.consumers import request

PORTS = {"Kestrel": 18121, "Go": 18122, "Node": 18123, "nginx": 18124,
         "C#": 18125, "Blood": 18126, "Rattle": 18127}
PAYLOAD = b"a\r\n"
REPLACEMENT = b"\xff\x00b"
CHUNKED = b"Transfer-Encoding: chunked\r\n"
TIMEOUT = 6


def examples():
    yield "fixed", b"Content-Length: 3\r\n", PAYLOAD, b"", False
    yield "two chunks", CHUNKED, b"1\r\na\r\n2\r\n\r\n\r\n0\r\n\r\n", b"", False
    yield "extension", CHUNKED, b"3;id=1\r\na\r\n\r\n0\r\n\r\n", b"", False
    for cut in range(len(BODY) + 1):
        yield f"trailer split {cut}", CHUNKED + b"Trailer: X-Note\r\n", BODY[:cut], BODY[cut:], True
    for name, headers, trailers, expected in note_cases():
        yield name, CHUNKED + headers, b"3\r\na\r\n\r\n0\r\n" + trailers + b"\r\n", b"", expected


def read(peer):
    with http.client.HTTPResponse(peer) as reply:
        reply.begin()
        assert reply.version == 11, reply.version
        return reply.status, reply.read(), reply.getheader(MARKER)


def check_origin(engine, port, index, fields, first, last, expect_note):
    # Only issue GET after reading the PUT response. One socket, no automatic retries.
    item = f"/item{index} HTTP/1.1\r\nHost: example.org\r\n".encode("ascii")
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer:
        peer.sendall(b"PUT " + item + fields + b"\r\n" + first)
        if last:
            peer.sendall(last)
        status, _, observed = read(peer)
        assert status == 201, status
        if engine != "nginx":
            expected = "yes" if expect_note else None
            assert observed == expected, (observed, expected)
        peer.sendall(b"GET " + item + b"Connection: close\r\n\r\n")
        result = read(peer)[:2]
        assert result == (200, PAYLOAD), result


def read_head(reader, status):
    # Keep one buffered stream across all responses. HTTPResponse.begin()
    # would silently skip 100, which is one of the observations here.
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 %d " % status) and line.endswith(b"\r\n"), line
    return http.client.parse_headers(reader)


def receive(reader, status, expected):
    fields = read_head(reader, status)
    if status in (100, 204):
        assert "Transfer-Encoding" not in fields and "Content-Length" not in fields
    elif fields.get_all("Transfer-Encoding") == ["chunked"]:
        assert "Content-Length" not in fields
        body = bytearray()
        while True:
            size_line = reader.readline()
            assert size_line.endswith(b"\r\n"), size_line
            size = int(size_line, 16)
            assert 0 <= size <= len(expected) - len(body), size
            body.extend(reader.read(size))
            assert reader.read(2) == b"\r\n"
            if not size:
                break
        assert body == expected, body
    else:
        assert "Transfer-Encoding" not in fields
        assert fields.get_all("Content-Length") == [str(len(expected))], fields
        data = reader.read(len(expected))
        assert data == expected, (data, expected)
    return fields.get_all(MARKER, [])


def check_pipeline(engine, port):
    for wait in (False, True):
        for trailer in (False, True):
            target = f"/pipeline-{int(wait)}-{int(trailer)}".encode("ascii")
            fields = CHUNKED + b"Trailer: X-Note\r\n" if trailer else b"Content-Length: 3\r\n"
            if wait:
                fields += b"Expect: 100-continue\r\n"
            head = request(b"PUT", target, fields)
            get = request(b"GET", target, b"Connection: close\r\n")
            batch = (BODY if trailer else PAYLOAD) + get
            try:
                with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                    if wait:
                        peer.sendall(head)
                        assert receive(reader, 100, b"") == []
                        peer.sendall(batch)
                    else:
                        peer.sendall(head + batch)
                    marker = receive(reader, 201, b"")
                    if engine != "nginx":
                        assert marker == (["yes"] if trailer else []), marker
                    assert receive(reader, 200, PAYLOAD) == []
                    assert reader.read(1) == b"", "expected EOF after the second final response"
            except Exception as error:
                raise RuntimeError(f"{engine} pipeline {wait=} {trailer=}") from error
    print(engine, "4 pipelines passed, including 2 with 100 Continue", flush=True)


def check_bodyless(engine, port):
    observed = []
    for method, conditional in ((b"HEAD", False), (b"GET", True), (b"HEAD", True)):
        target = f"/metadata-{method.decode()}-{int(conditional)}".encode("ascii")
        condition = b"If-None-Match: *\r\n" if conditional else b""
        status = 304 if conditional else 200
        batch = (request(b"PUT", target, b"Content-Length: 3\r\n") + PAYLOAD +
                 request(method, target, condition) + request(b"GET", target, b"Connection: close\r\n"))
        try:
            with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(batch)
                assert receive(reader, 201, b"") == []
                fields = read_head(reader, status)
                assert MARKER not in fields
                # RFC 9110 §8.6 allows omission or the equivalent GET length.
                # None of these applications uses a transfer coding for GET.
                assert "Transfer-Encoding" not in fields
                lengths = fields.get_all("Content-Length", [])
                assert lengths in ([], [str(len(PAYLOAD))]), fields
                observed.append(lengths[0] if lengths else "absent")
                # Read the next status immediately, even with a nonzero length.
                assert receive(reader, 200, PAYLOAD) == []
                assert reader.read(1) == b""
        except Exception as error:
            raise RuntimeError(f"{engine} {method!r} {status}") from error
    print(engine, "HEAD 200 / GET 304 / HEAD 304 Content-Length", observed, flush=True)


def check_replacement(engine, port):
    # Both reads have status 200 and length 3. Only the bytes distinguish
    # a stale read. Swap the encodings to catch a leaked trailer as well.
    for chunked_first in (False, True):
        target = f"/replace-{int(chunked_first)}".encode("ascii")

        def put(data, chunked):
            if chunked:
                return (request(b"PUT", target, CHUNKED + b"Trailer: X-Note\r\n") +
                        b"3\r\n" + data + b"\r\n0\r\nX-Note:end\r\n\r\n")
            return request(b"PUT", target, b"Content-Length: 3\r\n") + data

        batch = (put(PAYLOAD, chunked_first) + request(b"GET", target) +
                 put(REPLACEMENT, not chunked_first) + request(b"GET", target, b"Connection: close\r\n"))
        try:
            with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(batch)
                for status, value, chunked in ((201, PAYLOAD, chunked_first), (204, REPLACEMENT, not chunked_first)):
                    marker = receive(reader, status, b"")
                    if engine != "nginx":
                        assert marker == (["yes"] if chunked else []), marker
                    assert receive(reader, 200, value) == []
                assert reader.read(1) == b""
        except Exception as error:
            raise RuntimeError(f"{engine} replacement {chunked_first=}") from error
    print(engine, "2 pipelines returned the original and replacement bytes in order", flush=True)


def check_history(port, rows):
    batch = bytearray()
    for i, (method, target, data, _, _) in enumerate(rows):
        fields = b"Content-Length: %d\r\n" % len(data) if method == b"PUT" else b""
        if i + 1 == len(rows):
            fields += b"Connection: close\r\n"
        batch.extend(request(method, target, fields) + data)

    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(batch)
        for _, _, _, status, expected in rows:
            assert receive(reader, status, expected) == []
        assert reader.read(1) == b""


def nginx_command(binary, prefix, port):
    (prefix / "items").mkdir()
    (prefix / "logs").mkdir()
    config = prefix / "nginx.conf"
    config.write_text(f"""daemon off;
master_process off;
error_log stderr warn;
events {{}}
http {{
    access_log off;
    server {{
        listen 127.0.0.1:{port};
        root items;
        location / {{ dav_methods PUT; }}
    }}
}}
""")
    return [str(binary.resolve()), "-p", str(prefix) + "/", "-c", str(config)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--histories", action="store_true", help="check and replay the Lean two-key pipelines")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--include-libraries", action="store_true", help="also exercise the three project stores")
    group.add_argument("--libraries-only", action="store_true", help="exercise only the three project stores")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to enable checks")
    if not args.libraries_only and not (args.nginx and args.go_origin):
        parser.error("supply --nginx and --go-origin for the production comparison")
    with tempfile.TemporaryDirectory() as work:
        commands = {}
        subprocess.run(["dotnet", "--list-runtimes"], check=True)
        if not args.libraries_only:
            commands.update({
                "Kestrel": ["dotnet", str(HERE / "kestrel/bin/Release/net11.0/Origin.dll"), str(PORTS["Kestrel"])],
                "Go": [str(args.go_origin.resolve()), str(PORTS["Go"])],
                "Node": ["node", str(HERE / "origin.mjs"), str(PORTS["Node"])],
                "nginx": nginx_command(args.nginx, Path(work), PORTS["nginx"]),
            })
            for command in (["go", "version", str(args.go_origin)], ["node", "--version"], [str(args.nginx.resolve()), "-v"]):
                subprocess.run(command, check=True)
        if args.include_libraries or args.libraries_only:
            commands.update({
                "C#": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Store.dll"), str(PORTS["C#"])],
                "Blood": [str(HERE / "blood/store"), str(PORTS["Blood"])],
                "Rattle": [str(ROOT / "src/rattle/bazel-bin/store"), str(PORTS["Rattle"])],
            })
        cases = list(examples())
        sequences = histories() if args.histories else []
        for engine, command in commands.items():
            port = PORTS[engine]
            with server(command, port):
                for index, (case, *parts) in enumerate(cases):
                    try:
                        check_origin(engine, port, index, *parts)
                    except Exception as error:
                        raise RuntimeError(f"{engine} failed {case}") from error
                check_pipeline(engine, port)
                check_replacement(engine, port)
                check_bodyless(engine, port)
                for index, rows in enumerate(sequences):
                    try:
                        check_history(port, rows)
                    except Exception as error:
                        raise RuntimeError(f"{engine} failed history {index}") from error
                if sequences:
                    print(engine, len(sequences), "eight-request Lean histories passed", flush=True)
            note = "trailer unobserved" if engine == "nginx" else "trailer presence and absence checked"
            print(engine, len(cases), "PUT 201 then GET 200 with exact three bytes,", note, flush=True)


if __name__ == "__main__":
    main()
