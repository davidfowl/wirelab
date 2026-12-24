"""Check the optional CONNECT close exception without weakening Upgrade or interim processing."""
import argparse

if __package__:
    from . import handoff
else:
    import handoff


def status_cases():
    # A closing informational response gets a valid successor. Ignoring
    # the close would otherwise be indistinguishable from EOF.
    for status in range(100, 600):
        for method in ("connect", "upgrade"):
            for compat in (False, True):
                fields = b"Connection: close\r\n"
                if status == 101:
                    fields += handoff.OPTION + handoff.SELECT
                head = f"HTTP/1.1 {status} Status\r\n".encode() + fields + b"\r\n"
                if status < 200 and status != 101:
                    head += success(method)
                allowed = compat and method == "connect" and 200 <= status < 300
                yield method, compat, status, head, allowed


def success(method, fields=b""):
    start = handoff.OK if method == "connect" else handoff.SWITCH + handoff.OPTION + handoff.SELECT
    return start + fields + b"\r\n"


def schedules():
    for method, compat, status, head, allowed in status_cases():
        yield from reads(method, compat, str(status), head, str(status) if allowed else "failed")

    for method in ("connect", "upgrade"):
        for compat in (False, True):
            switched = "200" if method == "connect" else "101"
            closing = switched if compat and method == "connect" else "failed"
            for label, fields, answer in (
                ("mixed", b"cOnNeCtIoN:\tkeep-alive, ClOsE \t\r\n", closing),
                ("first", b"Connection: close\r\nConnection: keep-alive\r\n", closing),
                ("last", b"Connection: keep-alive\r\nConnection: close\r\n", closing),
                ("inside", b"Connection: disclose, closed, x-close\r\n", switched),
                ("framed", b"Connection: close\r\nContent-Length: 9\r\nTransfer-Encoding: chunked\r\n", closing),
                ("invalid", b"Connection: close, bad token\r\n", "failed"),
            ):
                yield from reads(method, compat, label, success(method, fields), answer)
            for label, fields, answer in (
                ("hint", b"Connection: keep-alive\r\n", switched),
                ("hint-close", b"Connection: CLOSE\r\nConnection: keep-alive\r\n", "failed"),
                ("hint-length", b"Content-Length: 0\r\n", "failed"),
                ("hint-coding", b"Transfer-Encoding: chunked\r\n", "failed"),
            ):
                hint = b"HTTP/1.1 103 Early Hints\r\n" + fields + b"\r\n"
                yield from reads(method, compat, label, hint + success(method), answer)


def reads(method, compat, name, head, answer):
    command = ("compat-" if compat else "") + method
    data = head + handoff.OPAQUE
    for width in (1, len(data)):
        ok = answer != "failed"
        count = len(head) if width == 1 else len(data)
        yield (f"close.{command}.{name} width={width}", command, width, data, answer,
               count if ok else None, handoff.OPAQUE if ok else b"")


def check(command):
    return handoff.check(command, schedules())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} close policy schedules.")
