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
from tests.interop import server
from tests.library.boundaries import BODY, MARKER, note_cases
from tests.library.consumers import EXAMPLES, HELLO, request

PORTS = {"Kestrel": 18121, "Go": 18122, "Node": 18123, "nginx": 18124}
PAYLOAD = b"a\r\n"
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


def check_library(port, fields, first, last, expect_note):
    # The example handlers echo instead of storing resources. Keep the body
    # encoding and the wait for the first response identical to the PUT run.
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer:
        peer.sendall(request(b"POST", b"/echo", fields) + first)
        if last:
            peer.sendall(last)
        echoed = read(peer)
        assert echoed == (200, PAYLOAD, "yes" if expect_note else None), echoed
        peer.sendall(request(b"GET", b"/", b"Connection: close\r\n"))
        result = read(peer)
        assert result == (200, HELLO, None), result


def receive(reader, status, expected):
    # Keep one buffered stream across all responses. HTTPResponse.begin()
    # would silently skip 100, which is one of the observations here.
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 %d " % status) and line.endswith(b"\r\n"), line
    fields = http.client.parse_headers(reader)
    if status == 100:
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
        assert reader.read(len(expected)) == expected
    return fields.get_all(MARKER, [])


def check_pipeline(engine, port, library=False):
    for wait in (False, True):
        for trailer in (False, True):
            target = f"/pipeline-{int(wait)}-{int(trailer)}".encode("ascii")
            fields = CHUNKED + b"Trailer: X-Note\r\n" if trailer else b"Content-Length: 3\r\n"
            if wait:
                fields += b"Expect: 100-continue\r\n"
            head = request(b"POST", b"/echo", fields) if library else request(b"PUT", target, fields)
            get = request(b"GET", b"/" if library else target, b"Connection: close\r\n")
            batch = (BODY if trailer else PAYLOAD) + get
            try:
                with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                    if wait:
                        peer.sendall(head)
                        assert receive(reader, 100, b"") == []
                        peer.sendall(batch)
                    else:
                        peer.sendall(head + batch)
                    marker = receive(reader, 200 if library else 201, PAYLOAD if library else b"")
                    if engine != "nginx":
                        assert marker == (["yes"] if trailer else []), marker
                    assert receive(reader, 200, HELLO if library else PAYLOAD) == []
                    assert reader.read(1) == b"", "expected EOF after the second final response"
            except Exception as error:
                raise RuntimeError(f"{engine} pipeline {wait=} {trailer=}") from error
    print(engine, "4 pipelines passed, including 2 with 100 Continue", flush=True)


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
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--go-origin", type=Path, required=True)
    parser.add_argument("--include-libraries", action="store_true", help="also exercise all three built hello examples")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to enable checks")
    with tempfile.TemporaryDirectory() as work:
        commands = {
            "Kestrel": ["dotnet", str(HERE / "kestrel/bin/Release/net11.0/Origin.dll"), str(PORTS["Kestrel"])],
            "Go": [str(args.go_origin.resolve()), str(PORTS["Go"])],
            "Node": ["node", str(HERE / "origin.mjs"), str(PORTS["Node"])],
            "nginx": nginx_command(args.nginx, Path(work), PORTS["nginx"]),
        }
        for command in (["dotnet", "--list-runtimes"], ["go", "version", str(args.go_origin)],
                        ["node", "--version"], [str(args.nginx.resolve()), "-v"]):
            subprocess.run(command, check=True)
        cases = list(examples())
        for engine, command in commands.items():
            port = PORTS[engine]
            with server(command, port):
                for index, (case, *parts) in enumerate(cases):
                    try:
                        check_origin(engine, port, index, *parts)
                    except Exception as error:
                        raise RuntimeError(f"{engine} failed {case}") from error
                check_pipeline(engine, port)
            note = "trailer unobserved" if engine == "nginx" else "trailer presence and absence checked"
            print(engine, len(cases), "PUT 201 then GET 200 with exact three bytes,", note, flush=True)

        if args.include_libraries:
            for language, (command, port) in EXAMPLES.items():
                with server(command + [str(port)], port):
                    for case, *parts in cases:
                        try:
                            check_library(port, *parts)
                        except Exception as error:
                            raise RuntimeError(f"{language} failed {case}") from error
                    check_pipeline(language, port, library=True)
                print(language, len(cases), "POST 200 with exact three bytes then GET 200, trailer signal checked", flush=True)


if __name__ == "__main__":
    main()
