"""Mutate one observation at a time in the saved two-selection runs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.library.busy_timeline import MS
from . import report


def runs():
    for line in Path(__file__).with_name("runs.jsonl").read_text().splitlines():
        yield json.loads(line)


def events(row, *names, peer="client"):
    port = row[peer]["port"]
    return sorted(e for e in row["events"] if e[2] == port and e[3] in names)


class Replay(TestCase):
    def test_saved(self):
        rows = list(runs())
        self.assertEqual([r["mode"] for r in rows], ["stale", "race", "race", "stale"])
        for row in rows:
            report.check(row)

    def reject(self, row):
        with self.assertRaises(ValueError):
            report.check(row)

    def test_missing_pair(self):
        for row in runs():
            first, _ = events(row, "candidate")
            decision, _ = events(row, "retire", "reject")
            row["events"].remove(first)
            row["events"].remove(decision)
            self.reject(row)

    def test_unpaired_decision(self):
        for row in runs():
            row["events"].remove(events(row, "candidate")[1])
            self.reject(row)

    def test_crossed_pairs(self):
        for row in runs():
            # Both candidate stamps still exist, but the watcher would have
            # opened a second selection before resolving the first.
            _, second = events(row, "candidate")
            first, _ = events(row, "retire", "reject")
            first[0], second[0] = second[0], first[0]
            self.reject(row)

    def test_observed_stamp(self):
        for row in runs():
            first, last = events(row, "retire", "reject")
            last[5] = first[4]
            self.reject(row)

    def test_one_tick_early(self):
        for index in (0, 1):
            for row in runs():
                with self.subTest(mode=row["mode"], selection=index):
                    candidate = events(row, "candidate")[index]
                    poll = max(e for e in row["events"] if e[3] == "queued" and e[0] < candidate[0])
                    # Keep the poll inside the scan's tick or earlier. The
                    # timestamp of the later candidate log stays unchanged.
                    candidate[5] = candidate[4] + 99
                    poll[0] = min(poll[0], candidate[5] * MS)
                    self.reject(row)

    def test_wrong_mode(self):
        for row in runs():
            row["mode"] = "race" if row["mode"] == "stale" else "stale"
            self.reject(row)

    def test_waiter_overlap(self):
        for row in runs():
            accept, = events(row, "accept", peer="waiter")
            release, = events(row, "release")
            accept[0] = release[0] - 1
            self.reject(row)

    def test_waiter_exchange(self):
        for name in ("idle", "read", "resume"):
            for row in runs():
                row["events"].remove(events(row, name, peer="waiter")[0])
                self.reject(row)
        for row in runs():
            events(row, "read", peer="waiter")[0][4] = 0
            self.reject(row)

    def test_waiter_shutdown_prefix(self):
        # The process can stop as soon as the queued client verifies its
        # response. It cannot release that slot before responding.
        for row in runs():
            response, = events(row, "respond", peer="waiter")
            row["events"].append([response[0] - 1, 0, row["waiter"]["port"], "release", 0, 0])
            self.reject(row)

    def test_wrong_owner(self):
        for row in runs():
            startup = next(e for e in row["events"] if e[3] == "accept")
            rogue = events(row, "candidate")[0].copy()
            rogue[2] = startup[2]
            row["events"].append(rogue)
            self.reject(row)

    def test_startup_overlap(self):
        for row in runs():
            release = next(e for e in row["events"] if e[3] == "release")
            release[0] = events(row, "accept")[0][0] + 1
            self.reject(row)

    def test_bad_clocks(self):
        for row in runs():
            row["client"]["sends"][0] = -1
            self.reject(row)

    def test_bad_port(self):
        for row in runs():
            for event in row["events"]:
                if event[2] == row["client"]["port"]:
                    event[2] = 65536
            row["client"]["port"] = 65536
            self.reject(row)

    def test_eof_before_close(self):
        for row in runs():
            close, = events(row, "close")
            row["client"]["sends"][2] = close[0] - 2
            row["client"]["eof"] = close[0] - 1
            self.reject(row)

    def test_missing_response(self):
        for row in runs():
            row["events"].remove(events(row, "replied")[1])
            self.reject(row)

    def test_launch_reuse(self):
        first, second, *_ = runs()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "repeat.jsonl"
            path.write_text("\n".join(map(json.dumps, (first, second, second, first))))
            with self.assertRaisesRegex(ValueError, "overlapping"):
                report.replay(path)

    def test_initial_idle(self):
        for row in runs():
            mark = events(row, "idle")[0]
            mark[0] = events(row, "candidate")[0][0] - 1
            mark[4] = mark[0] // MS
            self.reject(row)

    def test_partial_idle_read(self):
        for row in runs():
            events(row, "read")[1][4] = 1
            self.reject(row)

    def test_late_eof(self):
        for row in runs():
            row["client"]["eof"] = row["waiter"]["received"] + 1
            self.reject(row)
