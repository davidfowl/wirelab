"""Read the 304 before the 200 for each revision, using one connection."""
from contextlib import closing

from examples.apps.check import connection, request


def check(port):
    if not __debug__:
        raise RuntimeError("enable response assertions")
    path = "/tasks/7"
    seen = set()
    with closing(connection(port)) as peer:
        peer.connect()
        original = peer.sock
        previous = None
        # All values have equal length. Only a byte check catches a stale body.
        for value, status in ((b"old", 201), (b"new", 204), (b"end", 201)):
            guard = {"If_None_Match": "*"} if status == 201 else {"If_Match": previous}
            _, fields, data = request(peer, "PUT", path, status, value, **guard)
            tag = fields["ETag"]
            assert not data and tag and tag.startswith('"') and tag.endswith('"')
            assert fields.get_all("ETag") == [tag] and tag not in seen
            seen.add(tag)

            # HEAD must leave the full representation available to the next GET.
            stale = {"If_None_Match": previous} if previous else {}
            for _ in range(2):
                _, fields, data = request(peer, "GET", path, 304, If_None_Match=tag)
                assert fields.get_all("ETag") == [tag] and not data
                for method in ("HEAD", "GET"):
                    _, fields, data = request(peer, method, path, 200, **stale)
                    assert fields.get_all("ETag") == [tag]
                    assert fields.get_all("Content-Type") == ["text/plain"]
                    assert fields.get_all("Content-Length") == [str(len(value))]
                    assert data == (value if method == "GET" else b"")
            if status == 204:
                _, _, data = request(peer, "DELETE", path, 204, If_Match=tag)
                assert not data
                request(peer, "GET", path, 404)
            previous = tag
        assert peer.sock is original and original.fileno() >= 0
