"""Controls for the complete interim response and application boundary."""
import io
import unittest

if __package__:
    from . import continue_pipeline as probe
else:
    import continue_pipeline as probe


GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
ECHO = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\na\x00b"
HEALTH = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nok\n"
MISSING = b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\nConnection: close\r\n\r\nNot found"


def replay_wait(encoding, application, prefix=b""):
    """Replay the TLC wait cycle. The reader has no more bytes to offer."""
    class Waiting(io.BytesIO):
        def readline(self, limit=-1):
            if self.tell() == len(prefix):
                raise TimeoutError
            return super().readline(limit)

    head, writes = next((h, w) for label, h, w in probe.schedules()
                        if label.startswith(encoding + " ") and h)
    sent = []
    try:
        probe.exchange(sent.append, Waiting(prefix), head, writes, probe.SUCCESSORS[application])
    except ValueError as error:
        if not isinstance(error.__cause__, TimeoutError):
            raise
        if sent != [head] or not head.endswith(b"Expect: 100-continue\r\n\r\n"):
            raise ValueError("client sent content without a complete grant")
    else:
        raise ValueError("client did not wait for the grant")


class ContinuePipelineTests(unittest.TestCase):
    def test_schedules(self):
        cuts = set()
        for label, head, writes in probe.schedules():
            # Decode actual write positions independently of the schedule label.
            request, body = (head + b"".join(writes)).split(b"\r\n\r\n", 1)
            self.assertEqual(b"Expect: 100-continue" in request, bool(head))
            if b"Content-Length: 3" in request:
                content = b"a\x00b"
            else:
                self.assertIn(b"Transfer-Encoding: chunked", request)
                content = b"1\r\na\r\n2\r\n\x00b\r\n0\r\n\r\n"
            self.assertEqual(body, content + probe.NEXT)
            if head:
                self.assertEqual(head, request + b"\r\n\r\n")
                cut = len(writes[0]) if len(writes) > 1 else 0
            else:
                cut = len(writes[0]) - len(request) - 4 if len(writes) > 1 else -1
            key = len(content), bool(head), cut
            self.assertNotIn(key, cuts)
            cuts.add(key)
            for app, last in (("fixture", HEALTH), ("hello", MISSING)):
                with self.subTest(case=label, app=app):
                    reader = io.BytesIO((GRANT if head else b"") + ECHO + last)
                    sent = []
                    probe.exchange(sent.append, reader, head, writes, probe.SUCCESSORS[app])
                    self.assertEqual(sent, ([head] if head else []) + list(writes))
        expected = {(size, expect, cut) for size in (3, 18) for expect in (False, True)
                    for cut in range(0 if expect else -1, size + 1)}
        self.assertEqual(cuts, expected)

    def test_client_waits_for_whole_grant(self):
        for encoding in ("fixed", "chunked"):
            for prefix in (b"", GRANT[:-2], GRANT[:-2] + b"X-Test: ok\r\n"):
                replay_wait(encoding, "hello", prefix)

    def test_altered_response(self):
        head, writes = next((h, w) for _, h, w in probe.schedules() if h)
        for label, wire in (
            ("missing grant", ECHO + HEALTH),
            ("second grant", GRANT + GRANT + ECHO + HEALTH),
            ("reversed replies", GRANT + HEALTH + ECHO),
            ("wrong application", GRANT + ECHO + MISSING),
            ("lost echo byte", GRANT + ECHO[:-1] + HEALTH),
            ("early close", GRANT + ECHO.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n") + HEALTH),
            ("early EOF", GRANT + ECHO),
            ("extra bytes", GRANT + ECHO + HEALTH + b"x"),
        ):
            with self.subTest(case=label), self.assertRaises(ValueError):
                probe.exchange(lambda _: None, io.BytesIO(wire), head, writes, probe.SUCCESSORS["fixture"])
        with self.assertRaises(ValueError):
            probe.exchange(lambda _: None, io.BytesIO(GRANT + ECHO + HEALTH),
                           b"", (b"request",), probe.SUCCESSORS["fixture"])


if __name__ == "__main__":
    unittest.main()
