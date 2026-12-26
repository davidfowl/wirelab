"""Boundary and sensitivity controls for the offline counter."""
from unittest import TestCase

from .run import counts


class Window(TestCase):
    def test_half_open(self):
        # The read returns in the window but started before it. The wait
        # starts in the window and is interrupted later. Only the wait counts.
        lines = [
            '1.999999999 read(3, ""..., 100) = 45\n',
            '2.000000000 epoll_pwait2(4, [], 1, NULL, NULL, 8) = -1 EINTR (Interrupted system call)\n',
            '2.000000001 --- SIGTERM {si_signo=SIGTERM} ---\n',
            '2.000000002 close(3) = 0\n',
        ]
        self.assertEqual(counts(lines, 2000000000, 2000000002), {"epoll_pwait2/EINTR": 1})
        self.assertEqual(counts(lines, 1999999999, 2000000003),
                         {"read": 1, "epoll_pwait2/EINTR": 1, "close": 1})

    def test_added_wait_and_hidden_work(self):
        received = '2.000000000 recvfrom(4, ""..., 8192, 0, NULL, NULL) = 44\n'
        retry = '2.000000000 recvfrom(4, 0x1234, 8192, 0, NULL, NULL) = -1 EAGAIN (Try again)\n'
        flags = '2.000000000 fcntl(5, F_GETFL) = 0x802 (flags O_RDWR|O_NONBLOCK)\n'

        def check(lines):
            return counts(lines, 2000000000, 2000000001)

        self.assertEqual(check([retry, flags, received]),
                         {"recvfrom": 1, "recvfrom/EAGAIN": 1, "fcntl/F_GETFL": 1})
        self.assertEqual(check([received]), check([received.replace("= 44", "= 45")]))

    def test_bad_trace(self):
        with self.assertRaises(AssertionError):
            counts(["2.000000000 incomplete\n"], 2000000000, 2000000001)


class Replay(TestCase):
    def test_missing_duplicate_and_changed_send(self):
        import json
        from .check import HERE, batches

        rows = list(map(json.loads, (HERE / "review.jsonl").read_text().splitlines()))
        batches(rows, (250,))
        with self.assertRaises(AssertionError):
            batches(rows[:-1], (250,))
        with self.assertRaises(AssertionError):
            batches(rows + rows[:1], (250,))
        blood = next(row for row in rows if row["case"] == "3 B" and row["server"] == "Blood")
        blood["calls"]["sendto"] -= 1
        with self.assertRaises(AssertionError):
            batches(rows, (250,))
