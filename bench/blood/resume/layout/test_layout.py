from unittest import TestCase

from . import phase, replay, run


class Layout(TestCase):
    def setUp(self):
        self.data = run.timing.archive(run.HERE)

    def test_bundled(self):
        self.assertEqual(len(list(replay.batches())), 2)
        replay.check(self.data)

    def test_consistent_wrong_binary(self):
        for group in self.data.values():
            for row in group:
                if run.BUILDS[row["arm"]] == "cursor":
                    row["binary"] = "4"*64
        with self.assertRaisesRegex(ValueError, "wrong binary"):
            replay.check(self.data)

    def test_wrong_client(self):
        row = next(r for r in self.data["shared"] if r["case"] == "prompt")
        row["load"] = "6"*64
        with self.assertRaisesRegex(ValueError, "client build"):
            replay.check(self.data)

    def test_switch_repeats(self):
        row = next(r for r in self.data["apart"] if r["arm"] == "packedRepeat")
        row["arm"] = "packed"
        with self.assertRaisesRegex(ValueError, "order"):
            replay.check(self.data)

    def test_exact_probe_limit(self):
        row = next(r for r in self.data["apart"] if r["case"] == "fragments")
        row["periods"][0][1] = 10**9
        with self.assertRaisesRegex(ValueError, "probe"):
            replay.check(self.data)

    def test_wrong_placement(self):
        self.data["apart"][0]["server_cpus"] = [0]
        with self.assertRaisesRegex(ValueError, "placement"):
            replay.check(self.data)

    def test_no_followup(self):
        _, rows = next(replay.batches())
        rows[-1]["replies"].pop()
        with self.assertRaisesRegex(ValueError, "half coverage"):
            phase.check(rows, replay.BUILDS, False)

    def test_missing_slow_peer(self):
        _, rows = next(replay.batches())
        rows[0]["dials"].pop(0)
        with self.assertRaisesRegex(ValueError, "half coverage"):
            phase.check(rows, replay.BUILDS, False)

    def test_fresh_request_before_connection(self):
        _, rows = next(replay.batches())
        rows[0]["replies"][0][0] = rows[0]["dials"][-1][0]
        with self.assertRaisesRegex(ValueError, "clock order"):
            phase.check(rows, replay.BUILDS, False)

    def test_cpu_is_not_wall(self):
        _, rows = next(replay.batches())
        rows[0]["cpu"].reverse()
        with self.assertRaisesRegex(ValueError, "CPU"):
            phase.check(rows, replay.BUILDS, False)

    def test_changed_total(self):
        _, rows = next(replay.batches())
        rows[0]["result"] = "160 unfinished heads, a new client served 9000 ms after the first"
        with self.assertRaisesRegex(ValueError, "guard time"):
            phase.check(rows, replay.BUILDS, False)
