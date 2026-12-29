"""Check the three public clients against the rules for any sender or recipient.

evidence/RFC9112.md cites these cases by name. The servers have their own tests for the same
sentences. Each case runs with the replies in one write and in single bytes."""
import os
import socket
import subprocess
import sys

from tests.library.client_rules import NONE, OK, TIMEOUT, Exchange, failures, good, read, refused
from tests.library.clients import CLIENTS, STREAMING

STATUS = b"HTTP/1.1 200 OK\r\n"
OLD = b"HTTP/1.0 200 OK\r\n"
SIZED = b"Content-Length: 2\r\n"
CODED = b"Transfer-Encoding: chunked\r\n"
LENGTHS = (31, 32, 33, 65, 34, 5, 33)
TEST = b"X-Test: one\r\nX-Test: two\r\n"  # What the examples send in the mode that prints fields.


def taken(name, *replies, out=b"200 2\nok"):
    """The client reports each reply and sends the next request on the same connection."""
    exchanges = [Exchange("GET", f"/{number}", reply=reply) for number, reply in enumerate(replies, 1)]
    return good(name, *exchanges, Exchange("GET", "/last", reply=NONE), out=out * len(replies) + b"204 0\n")


def fields(name, reply, headers, trailers=b""):
    """The client reports these fields and no others, in this order."""
    return good(name, Exchange("GET", "/1", TEST, reply=reply), Exchange("GET", "/2", TEST, reply=NONE),
                out=headers + b"\r\n" + trailers + b"\r\n200 2\nok\r\n\r\n204 0\n", mode="sections")


CASES = [
    # What the client reads.
    fields("bytes above 127 in a reply's field", STATUS + b"X-A: \xe9\xff\x80\r\n" + SIZED + b"\r\nok",
           b"x-a:\xe9\xff\x80\r\ncontent-length:2\r\n"),
    fields("white space around a reply's field value", STATUS + b"X-A: \t one two\t \r\nX-B:three\r\nX-C:\r\n" + SIZED + b"\r\nok",
           b"x-a:one two\r\nx-b:three\r\nx-c:\r\ncontent-length:2\r\n"),
    # Rattle keeps the first 32 bytes of a name in a fixed buffer. A long name must not reach the next one.
    fields("names of 31 to 65 bytes in both cases", STATUS + b"".join(b"%s: %d\r\n" % ((b"Ab-9" * 17)[:size], size) for size in LENGTHS) + SIZED + b"\r\nok",
           b"".join(b"%s:%d\r\n" % ((b"ab-9" * 17)[:size], size) for size in LENGTHS) + b"content-length:2\r\n"),
    fields("a trailer with the name of a header", STATUS + b"X-A: head\r\n" + CODED + b"\r\n2\r\nok\r\n0\r\nX-A: tail\r\nX-New: 1\r\n\r\n",
           b"x-a:head\r\ntransfer-encoding:chunked\r\n", b"x-a:tail\r\nx-new:1\r\n"),
    *refused("bare LF in a reply", b"HTTP/1.1 200 OK\nContent-Length: 2\r\n\r\nok", STATUS + b"Content-Length: 2\n\r\nok",
             STATUS + SIZED + b"\nok", STATUS + CODED + b"\r\n2\nok\r\n0\r\n\r\n"),
    *refused("bare CR in a reply", b"HTTP/1.1 200 O\rK\r\n" + SIZED + b"\r\nok", STATUS + b"X-A: one\rtwo\r\n" + SIZED + b"\r\nok",
             STATUS + b"Content-Length: 2\r3\r\n\r\nok"),
    *refused("a control byte in a reply's field", *(STATUS + b"X-A: one" + byte + b"two\r\n" + SIZED + b"\r\nok"
                                                    for byte in (b"\0", b"\x01", b"\x1f", b"\x7f"))),
    *refused("white space before the first field of a reply", STATUS + b" X-A: one\r\n" + SIZED + b"\r\nok",
             STATUS + b"\t" + SIZED + b"\r\nok"),
    *[good("a reply in HTTP/1.0", Exchange("GET", "/1", reply=OLD + rest + b"ok"), out=b"200 2\nok")
      for rest in (SIZED + b"\r\n", b"Connection: keep-alive\r\n" + SIZED + b"\r\n")],
    *refused("an interim reply in HTTP/1.0", b"HTTP/1.0 100 Continue\r\n\r\n" + OLD + SIZED + b"\r\nok",
             b"HTTP/1.0 103 Early Hints\r\n\r\n" + OK, b"HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.0 100 \r\n\r\n" + OK),
    *refused("a version close to HTTP/1.0", *(version + b" 200 OK\r\n" + SIZED + b"\r\nok" for version in
                                              (b"HTTP/0.9", b"http/1.0", b"HTTP/1.00", b"HTTP/01.0", b"HTTP/1,0", b"HTTP/2.0"))),
    taken("a reply in HTTP/1.2 or 1.9", OK.replace(b"/1.1", b"/1.2"), OK.replace(b"/1.1", b"/1.9")),
    *refused("a reply in HTTP/1.0 with Transfer-Encoding", b"HTTP/1.0 200 OK\r\n" + CODED + b"\r\n2\r\nok\r\n0\r\n\r\n",
             b"HTTP/1.0 200 OK\r\n" + CODED + SIZED + b"\r\nok"),
    taken("chunk sizes in both cases of hex", STATUS + CODED + b"\r\na\r\n0123456789\r\n000A\r\n0123456789\r\n0\r\n\r\n",
          out=b"200 20\n01234567890123456789"),
    *refused("a chunk size past every integer", *(STATUS + CODED + b"\r\n" + size + b"\r\nok\r\n0\r\n\r\n"
                                                  for size in (b"100000002", b"8000000000000002", b"10000000000000002", b"f" * 40))),
    *refused("a length past every integer", *(STATUS + b"Content-Length: " + size + b"\r\n\r\nok"
                                              for size in (b"4294967298", b"9223372036854775810", b"18446744073709551618", b"9" * 40))),
    *refused("a parameter on a coding in a reply", *(STATUS + b"Transfer-Encoding: " + coding + b"\r\n\r\n2\r\nok\r\n0\r\n\r\n"
                                                     for coding in (b"chunked;a=b", b"gzip;q=1, chunked"))),
    taken("chunk extensions nobody knows", STATUS + CODED + b'\r\n2;a;b=c;d="\\";e"\r\nok\r\n0;f\r\n\r\n',
          STATUS + CODED + b"\r\n2 ;\ta = b\r\nok\r\n0\r\n\r\n"),
    taken("fields nobody knows", STATUS + b"X-Unknown: ;,=\"\r\n" + SIZED + b"\r\nok",
          STATUS + CODED + b"\r\n2\r\nok\r\n0\r\nX-Unknown: ;,=\"\r\n\r\n"),
    good("empty elements in the Connection of a reply", Exchange("GET", "/1", reply=STATUS + b"Connection: , ,x,,CLOSE ,\r\n" + SIZED + b"\r\nok"),
         out=b"200 2\nok"),
    *refused("a framing field in the trailers of a reply", *(STATUS + CODED + b"\r\n2\r\nok\r\n0\r\n" + line + b"\r\n"
                                                             for line in (CODED, SIZED, b"Host: other.test\r\n", b"Authorization: x\r\n", b"Content-Type: x/y\r\n"))),
    *refused("a coding we do not know in a reply", *(STATUS + b"Transfer-Encoding: " + coding + b"\r\n\r\n2\r\nok\r\n0\r\n\r\n"
                                                      for coding in (b"gzip, chunked", b"gzip"))),
    # What the client writes.
    good("a request line of 8192 bytes", Exchange("GET", "/" + "a" * 8178), Exchange("GET", "/"), out=b"200 2\nok200 2\nok"),
    good("a field name twice in a request", Exchange("GET", "/1", TEST), Exchange("GET", "/2", TEST, reply=NONE),
         out=b"content-length:2\r\n\r\n\r\n200 2\nok\r\n\r\n204 0\n", mode="sections"),
]


def bad_fields(command):
    """The caller gives 18 fields it may not set, a HEAD with content and a GET for host and port.
    Only the sound request after them reaches the wire, and then a POST with no content."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        with subprocess.Popen([*command, "--fields", str(port)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(TIMEOUT)
                    for sound in (Exchange("GET", "/1", b"X-A: one\ttwo\r\n"), Exchange("POST", "/2", b"Content-Length: 0\r\n")):
                        expected = sound.head(port)
                        actual = read(peer, len(expected))
                        assert actual == expected, f"bad_fields(): sent {actual!r}, expected {expected!r}"
                        peer.sendall(NONE)
                    assert peer.recv(1) == b"", "bad_fields(): sent more"
                output, _ = proc.communicate(timeout=TIMEOUT)
            finally:
                if proc.poll() is None:
                    proc.kill()
    assert output == b"204\n204\n" and proc.returncode == 0, f"bad_fields(): {output!r}, exit {proc.returncode}"


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    # "rust" is a rustc build of the Rattle client and its checks. It carries no native verdict.
    commands = dict(CLIENTS, rust=[os.environ.get("RUST_CLIENT", "")])
    adapters = dict(STREAMING, rust=[os.environ.get("RUST_CHECKS", "")])
    failed = False
    for name in sys.argv[1:] or CLIENTS:
        found = failures(commands[name], CASES)
        try:
            bad_fields(adapters[name])
        except (AssertionError, OSError, subprocess.SubprocessError) as error:
            found.append(str(error))
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, len(CASES), "shared cases passed, whole and bytewise, and 20 bad requests refused", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
