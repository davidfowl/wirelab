"""Hold a two-byte POST across a private nginx origin restart."""
from http.client import HTTPConnection

from bench.soak.run import checksum


def payload(tag):
    if type(tag) is not int or not 0 <= tag <= 255:
        raise ValueError("expected a one-byte offer tag")
    return bytes((tag, 255 - tag))


def start(port, tag):
    data = payload(tag)
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("POST", "/sum", body=data[:1], headers={
            "Host": "wirelab.test", "X-WireLab-Offer": str(tag),
            "Content-Length": "2", "Connection": "close",
        })
        return connection
    except BaseException:
        connection.close()
        raise


def validate(row, tag, *, interrupted=False):
    data = payload(tag)
    status = 502 if interrupted else 200
    expected = dict(tag=tag, status=status, upstream=status)
    if not isinstance(row, dict) or any(type(row.get(key)) is not int for key in expected):
        raise ValueError("missing or invalid offer or status")
    if interrupted:
        size = row.get("body_bytes")
        if type(size) is not int or size <= 0:
            raise ValueError("missing nginx error body")
        expected["body_bytes"] = size
    else:
        expected["body_hex"] = (b"2 %d" % checksum(data)).hex()
    if row != expected:
        raise ValueError("wrong offer, upstream result or body")


def finish(connection, tag, *, interrupted=False):
    try:
        if not interrupted:
            connection.send(payload(tag)[1:])
        with connection.getresponse() as response:
            if response.headers.get_all("X-WireLab-Upstream") != [str(response.status)]:
                raise ValueError("expected one matching upstream status")
            row = dict(tag=tag, status=response.status, upstream=response.status)
            if interrupted:
                row["body_bytes"] = size = len(response.read())
            else:
                # HTTPResponse.read() stops at Content-Length. Check the
                # closing socket too, including any buffered surplus bytes.
                if not response.will_close:
                    raise ValueError("expected a closing response")
                body = response.fp.read()
                row["body_hex"] = body.hex()
                size = len(body)
            if response.chunked or response.headers.get_all("Content-Length") != [str(size)]:
                raise ValueError("incomplete or inconsistent response length")
            validate(row, tag, interrupted=interrupted)
            return row
    finally:
        connection.close()
