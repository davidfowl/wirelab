"""Replay the nginx connection limit and the release of one holder offline."""
from unittest import TestCase

from .capacity import check_log

UPSTREAM = "127.0.0.1:8000"
BUSY = "41 GET /echo?busy REJECTED - - 503\n"
FRESH = f"42 GET /echo?fresh PASSED {UPSTREAM} 200 200\n"


def holder(index):
    return f"{41 + index % 2} POST /sum?{index} PASSED {UPSTREAM} 200 200\n"


# Once the replacement completes, the remaining holders may finish in any order.
TAIL = "".join(holder(i) for i in range(55, 0, -1))
LOG = BUSY + holder(0) + FRESH + TAIL


class Capacity(TestCase):
    def test_two_workers_share_the_limit(self):
        self.assertEqual(check_log(LOG, 8000), dict(held=56, rejected=1, replacement=1, split=[28, 28]))

    def test_complete_unique_holders(self):
        for name, text in (
            ("missing", LOG.removesuffix(holder(1))),
            ("duplicate", LOG.replace(holder(1), holder(3))),
            ("extra", LOG + holder(1)),
            ("partial", LOG.rstrip()),
            ("one worker", LOG.replace("42 ", "41 ")),
            ("second worker only serves replacement", LOG.replace("42 POST", "41 POST")),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_log(text, 8000)

    def test_local_refusal_and_single_upstream_attempts(self):
        for name, before, after in (
            ("upstream refusal", "REJECTED - - 503", f"PASSED {UPSTREAM} 503 503"),
            ("rejected but sent", "REJECTED - -", f"REJECTED {UPSTREAM} 503"),
            ("retry", f"{UPSTREAM} 200 200", f"{UPSTREAM}, {UPSTREAM} 502, 200 200"),
            ("wrong origin", UPSTREAM, "127.0.0.1:8001"),
            ("wrong upstream status", "200 200", "503 200"),
            ("wrong downstream status", "200 200", "200 503"),
            ("failed replacement", FRESH, FRESH.replace("200 200", "503 503")),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_log(LOG.replace(before, after, 1), 8000)

    def test_release_order(self):
        for name, text in (
            ("early release", holder(0) + BUSY + FRESH + TAIL),
            ("early replacement", BUSY + FRESH + holder(0) + TAIL),
            ("wrong release", BUSY + holder(1) + FRESH + TAIL.replace(holder(1), holder(0))),
            ("another release before replacement", BUSY + holder(0) + TAIL + FRESH),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_log(text, 8000)
