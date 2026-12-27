"""Check a persistent echo followed by a closing health request on loopback."""
import argparse
import socket

if __package__:
    from . import run
else:
    import run

PAYLOAD = b"a\x00b"
BODIES = {
    "fixed": (b"Content-Length: 3\r\n", PAYLOAD),
    "chunked": (b"Transfer-Encoding: chunked\r\n", b"1\r\na\r\n2\r\n\x00b\r\n0\r\n\r\n"),
}
NEXT = b"GET /health HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n"
# The caller selects the application contract before starting the server.
SUCCESSORS = {"hello": (404, b"Not found"), "fixture": (200, b"ok\n")}


def schedules():
    """Yield the writes before and after the optional Continue barrier."""
    for name, (framing, body) in BODIES.items():
        for expect in (False, True):
            head = (b"POST /echo HTTP/1.1\r\nHost: example.org\r\n" + framing
                    + (b"Expect: 100-continue\r\n" if expect else b"") + b"\r\n")
            if not expect:
                yield f"{name} single write", b"", (head + body + NEXT,)
            for cut in range(len(body) + 1):
                # Include the boundary before the successor. Neither endpoint
                # can assume that two writes produce two distinct socket reads.
                prefix = body[:cut] if expect else head + body[:cut]
                writes = (prefix, body[cut:] + NEXT) if prefix else (body + NEXT,)
                yield f"{name} expect={expect} cut={cut}", head if expect else b"", writes


def exchange(send, reader, grant_head, writes, successor):
    if grant_head:
        # RFC 9110 §10.1.1. This client waits for the complete interim
        # response. Only the nonempty, accepted upload is in this profile.
        send(grant_head)
        try:
            run.reply(reader, {"status": 100})
        except TimeoutError as error:
            raise ValueError("waiting for 100 Continue with body withheld") from error
    for part in writes:
        send(part)
    # RFC 9112 §9.3.2. The two applications agree on echo and deliberately
    # disagree on the next request, even when both status codes are 200.
    fields = run.reply(reader, {"status": 200, "length": len(PAYLOAD)}, PAYLOAD)
    for value in fields.get(b"connection", []):
        if any(token.strip().lower() == b"close" for token in value.split(b",")):
            raise ValueError("echo advertised connection close")
    status, data = successor
    run.reply(reader, {"status": status, "length": len(data),
                       "fields": {"connection": "close"}}, data)
    run.equal(reader.read(1), b"", "EOF")


def check(address, application):
    successor = SUCCESSORS[application]
    count = 0
    for label, head, writes in schedules():
        try:
            with socket.create_connection(address, run.TIMEOUT) as peer, peer.makefile("rb") as reader:
                exchange(peer.sendall, reader, head, writes, successor)
        except (OSError, ValueError) as error:
            raise ValueError(f"{application} {label}: {error}") from error
        count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("application", choices=SUCCESSORS)
    parser.add_argument("command", nargs="+", help="server executable and arguments, with optional {port}")
    args = parser.parse_args()
    with run.endpoint(args.command, 0) as address:
        print(args.application, check(address, args.application), "echo and reuse schedules passed")
