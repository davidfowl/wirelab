"""Distinguish an unacknowledged reload from the earlier, acknowledged handoff."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from . import early_loss, paced_loss, pressure, takeover

HERE = Path(__file__).parent


def read(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


class EarlyLossTests(TestCase):
    def setUp(self):
        self.rows = read("early.json.gz")
        self.row = self.rows[1]
        self.step = self.row["step"]

    def test_failed_traffic_is_still_a_failure(self):
        raw = gzip.decompress((HERE / "early.json.gz").read_bytes())
        self.assertEqual(sha256(raw).hexdigest(),
                         "7e00468681b3c55dce3ccb5e51618410f475a655732e57187712e9b5ce40082c")
        self.assertEqual([row.get("failure") for row in self.rows], [None, "ValueError"])
        with self.assertRaisesRegex(ValueError, "scheduled traffic miss"):
            early_loss.validate(self.rows)

    def test_order_and_misses_in_both_directions(self):
        observer = "b890cba3defc8412e4536ff6c275c9bad4413bd3"
        pair = paced_loss.targets(paced_loss.RC9)
        traces = []
        expected = [(5961, 39, 112262393, 0), (5983, 17, 149432025, 2)]
        for row, direction, builds, totals in zip(self.rows, pressure.DIRECTIONS, (pair, pair[::-1]),
                                                   expected, strict=True):
            self.assertIs(row["checked_after"], True)
            score = paced_loss.inspect_window(row, direction, builds, observer, early_loss.check_control)
            self.assertEqual(score["issues"], ["unsent or failed offers", "mixed p99 over budget or absent"])
            window, = score["windows"]
            step = row["step"]
            during = sum(step["reload"] <= i * 1_000_000_000 // window["rate"] < step["stopped"]
                         for lane in row["offers"]["lanes"] for i, state, _, _ in lane["turns"]
                         if state == "skipped")
            self.assertEqual((window["checked"], window["skipped"], window["due_to_check_p99_ns"], during),
                             totals)
            self.assertEqual(window["attempted"], window["checked"])
            traces.append(takeover.trace(f"{direction} without acknowledgement", early_loss.MARKS))
        self.assertEqual("\n".join(traces), (HERE / "early.trace").read_text())

    def test_acknowledged_handoff_is_different_evidence(self):
        with self.assertRaises(ValueError):
            early_loss.validate(read("steady.json.gz"))

    def test_wrong_handoff(self):
        step = self.step
        pid = step["primary_pid"]
        for change in (dict(lost=step["first"], first=step["lost"]),
                       dict(reload_senders=[]), dict(reload_senders=[pid, pid]),
                       dict(reload_senders=[pid + 1]), dict(channel_eof=False),
                       dict(retained=step["retained"][:1]), dict(first_worker=1 - step["first_worker"]),
                       dict(stopped=step["exited"] - 1)):
            with self.subTest(change=change), patch.dict(step, change), self.assertRaises(ValueError):
                early_loss.check_control(self.row, pressure.template())

    def test_no_worker_retired_at_first_observation(self):
        worker = self.row["workers"][self.step["first_worker"]]
        self.step["at_first"]["events"][worker] = ["gracefully shutting down"]
        with self.assertRaises(ValueError):
            early_loss.check_control(self.row, pressure.template())

    def test_extra_successor_even_when_both_observations_agree(self):
        extra = str(max(map(int, self.row["workers"])) + 1)
        for state in (self.step["at_first"], self.row):
            state["workers"].append(extra)
            state["events"][extra] = []
        with self.assertRaises(ValueError):
            early_loss.check_control(self.row, pressure.template())
