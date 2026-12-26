"""Exercise the policy split independently of running servers."""
import io
import unittest
from unittest.mock import MagicMock, patch

from comparison.boundary import run

REJECT = b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
ABSENT = b"HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
CREATED = b"HTTP/1.1 201 Created\r\nContent-Length: 0\r\n\r\n"
FOUND = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\na\r\n"


def peer(*responses):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.makefile.side_effect = [io.BytesIO(response) for response in responses]
    return connection


def exercise(engine, first, second=None, index=2):
    with patch.object(run.socket, "create_connection", side_effect=[first, second]) as connect:
        result = run.check_origin(engine, 18121, index, *list(run.examples())[index])
        assert connect.call_count == (1 if result else 2)
        return result


class StorePolicy(unittest.TestCase):
    def test_references(self):
        for engine in ("Kestrel", "Go", "Node", "nginx"):
            with self.subTest(engine=engine):
                self.assertTrue(exercise(engine, peer(CREATED, FOUND)))
                with self.assertRaises(AssertionError):
                    exercise(engine, peer(REJECT), peer(ABSENT))

    def test_project(self):
        for engine in ("C#", "Blood", "Rattle"):
            with self.subTest(engine=engine):
                first, second = peer(REJECT), peer(ABSENT)
                self.assertFalse(exercise(engine, first, second))
                self.assertEqual(first.sendall.call_count, 1)
                self.assertIn(b"PUT /item2 HTTP/1.1", first.sendall.call_args.args[0])
                self.assertIn(b"3;id=1", first.sendall.call_args.args[0])
                self.assertIn(b"GET /item2 HTTP/1.1", second.sendall.call_args.args[0])
                with self.assertRaises(AssertionError):
                    exercise(engine, peer(CREATED, FOUND))
                self.assertTrue(exercise(engine, peer(CREATED, FOUND), index=1))
                with self.assertRaises(AssertionError):
                    exercise(engine, peer(REJECT), peer(ABSENT), index=1)

    def test_empty_response_fields(self):
        for extra in (b"Transfer-Encoding: chunked", b"X-Observed-Note: yes",
                      b"Content-Length: 0", b"Connection: close"):
            for index in (0, 1):
                replies = [REJECT, ABSENT]
                replies[index] = replies[index][:-2] + extra + b"\r\n\r\n"
                with self.subTest(index=index, extra=extra), self.assertRaises(AssertionError):
                    exercise("Blood", peer(replies[0]), peer(replies[1]))

    def test_refusal_requires_close_and_absence(self):
        for first, second in ((REJECT + b"x", ABSENT), (REJECT, FOUND),
                              (REJECT.replace(b"close", b"keep-alive"), ABSENT),
                              (REJECT, ABSENT.replace(b"close", b"keep-alive")),
                              (REJECT.replace(b"Length: 0", b"Length: 1"), ABSENT),
                              (REJECT, ABSENT.replace(b"Length: 0", b"Length: 1")),
                              (REJECT[:-2], ABSENT), (REJECT, ABSENT[:-2]),
                              (REJECT, ABSENT + b"x")):
            with self.subTest(first=first, second=second), self.assertRaises(AssertionError):
                exercise("C#", peer(first), peer(second))
