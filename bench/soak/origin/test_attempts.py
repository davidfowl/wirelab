"""Check a two-sweep steady log with one skip and one refused upload."""
from unittest import TestCase

from .. import paced
from . import attempts, replay


def window():
    lanes = []
    for index in range(20):
        lane = dict.fromkeys(paced.COUNTS, 0)
        lane.update(scheduled=2, turns=[], lag_ns=[], due_ns=[])
        for ordinal in (index, index + 20):
            due = ordinal * 25_000_000
            if ordinal == 0:
                lane["skipped"] += 1
                lane["turns"].append([ordinal, "skipped", 500_000_000, None])
                continue
            outcome = "refused" if ordinal == 14 else "checked"
            lane["turns"].append([ordinal, outcome, due, due + 100])
            lane["attempted"] += 1
            lane[outcome] += 1
            lane["lag_ns"].append(0)
            if outcome == "checked":
                lane["due_ns"].append(100)
        lanes.append(lane)
    return dict(period=3, seconds=1, rate=40, **paced.summarize(lanes, 2))


def line(i):
    downloads = {11: 1000000, 12: 0, 13: 1, 30: 0, 31: 1, 32: 16384}
    request = "GET /echo"
    if i in downloads:
        request = f"GET /bytes/{downloads[i]}"
    elif i in (14, 15, 16, 33, 34, 35):
        request = "POST /sum"
    status = 503 if i == 14 else 200
    return f"{i} {request} PASSED 127.0.0.1:8000 {status} {status}\n"


LOG = "".join(line(i) for i in range(39, 0, -1))


class Attempts(TestCase):
    def test_unordered_completions(self):
        offers = window()
        replay.check(offers)
        self.assertEqual(attempts.check_log(LOG, 8000, offers), dict(checked=38, refused=1))

    def test_exactly_one_complete_line_per_attempt(self):
        for name, text in (
            ("missing", LOG.removesuffix(line(1))),
            ("duplicate replacing another", LOG.removesuffix(line(1)) + line(2)),
            ("extra", LOG + line(40)),
            ("skipped", LOG + line(0)),
            ("partial", LOG.rstrip()),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                attempts.check_log(text, 8000, window())

    def test_report_both_missing_ids_even_on_failed_lanes(self):
        offers = window()
        for index in (18, 19):
            offers["lanes"][index]["turns"][-1][1] = "failed"
        offers["failed"] = 2
        log = LOG.replace(line(39), "").replace(line(38), "")
        with self.assertRaisesRegex(ValueError, r"missing \[38, 39\]"):
            attempts.check_log(log, 8000, offers)

    def test_same_total_identifies_the_replaced_offer_and_duplicate(self):
        with self.assertRaisesRegex(ValueError, r"missing \[1\], duplicate \[2\]"):
            attempts.check_log(LOG.removesuffix(line(1)) + line(2), 8000, window())

    def test_route_and_both_statuses(self):
        for before, after in (
            ("POST /sum", "GET /sum"),
            ("/bytes/16384", "/bytes/1"),
            ("/echo", "/sum"),
            ("8000", "8001"),
            ("PASSED 127.0.0.1:8000 503 503", "REJECTED - - 503"),
            ("8000 200 200", "8000, 127.0.0.1:8000 502, 200 200"),
            ("200 200", "503 200"),
            ("503 503", "503 200"),
            ("503 503", "200 200"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                attempts.check_log(LOG.replace(before, after, 1), 8000, window())

    def test_failed_turn_with_or_without_a_logged_success(self):
        offers = window()
        offers["lanes"][19]["turns"][-1][1] = "failed"
        for text in (LOG, LOG.removeprefix(line(39))):
            with self.assertRaises(ValueError):
                attempts.check_log(text, 8000, offers)

    def test_get_cannot_count_as_a_refused_upload(self):
        offers = window()
        offers["lanes"][19]["turns"][-1][1] = "refused"
        with self.assertRaises(ValueError):
            attempts.check_log(LOG.replace("200 200", "503 503", 1), 8000, offers)
