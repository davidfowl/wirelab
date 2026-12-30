"""Exercise the observer offline, including delays outside the service interval."""
from contextlib import closing
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

from bench.overload import vacancy


GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
OK = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"


class Vacancy(TestCase):
    def setUp(self):
        self.answers = [GRANT + OK % 1 + bytes([byte]) for byte in b"ABCDEFGH"]
        self.answers.append(OK % 2 + b"ok")

    def observe(self, *, early=None, verified=1_100_000_001):
        peers = [Mock() for _ in self.answers]
        for peer, answer in zip(peers, self.answers):
            peer.makefile.return_value = BytesIO(answer)

        def wait(readers, *args):
            self.assertCountEqual(readers, peers)
            for owner in peers[:-1]:
                owner.sendall.assert_called_once_with(vacancy.UPLOAD)
            peers[-1].sendall.assert_called_once_with(vacancy.GET)
            return ([] if early is None else [peers[early]]), [], []

        with (patch.object(vacancy, "create_connection", side_effect=map(closing, peers)),
              patch.object(vacancy, "select", side_effect=wait),
              patch.object(vacancy, "monotonic_ns", side_effect=[0, 50_000_000, 900_000_000, verified])):
            row = vacancy.measure(18761)
            for peer in peers:
                peer.shutdown.assert_called_once_with(vacancy.SHUT_WR)
            return row

    def test_total_miss_survives_fast_service(self):
        # Requested 200 ms, observed 850 ms behind the owners.
        self.assertEqual(self.observe(), dict(owners=8, hold_ms=200, connect_send_us=50_000,
                                             queue_wait_us=850_000, service_upper_us=200_001,
                                             total_us=1_100_000, total_miss=True, service_miss=False))

    def test_strict_deadlines_before_rounding(self):
        for key, limit in (("total_miss", 1_000_000_000), ("service_miss", 1_900_000_000)):
            self.assertFalse(self.observe(verified=limit - 1)[key])
            self.assertTrue(self.observe(verified=limit)[key])

    def test_readable_before_release(self):
        for early in (0, -1):
            with self.subTest(peer=early), self.assertRaisesRegex(ValueError, "readable"):
                self.observe(early=early)

    def test_requires_every_grant_echo_and_waiter(self):
        for index, answer in ((0, OK % 1 + b"A"), (7, GRANT + OK % 1 + b"X"),
                              (-1, OK % 2 + b"no"), (-1, OK % 2 + b"ok!")):
            with self.subTest(peer=index, answer=answer), patch.object(self, "answers", self.answers.copy()):
                self.answers[index] = answer
                with self.assertRaises(ValueError):
                    self.observe()
