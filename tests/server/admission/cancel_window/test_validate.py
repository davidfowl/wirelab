"""Challenge the ordering and identity of the cancellation-window observations."""
from dataclasses import replace
import json
from pathlib import Path
from unittest import TestCase

from tests.library import busy_timeline as timeline, idle_slots
from tests.server.admission.cancel_window.validate import check


def fixture(mode):
    folder = Path(__file__).with_name("fixtures") / mode
    return json.loads((folder / "clients.json").read_text()), list(timeline.events(folder / "server.log"))


class CancellationWindow(TestCase):
    def setUp(self):
        self.trace, self.rows = fixture("window")
        self.client = self.trace["client"]
        self.waiter = self.trace["waiter"]
        self.own = [e for e in self.rows if e.port == self.client["port"]]

    def event(self, name):
        return timeline.one(self.own, name)

    def changed(self, target, **kwargs):
        return [replace(e, **kwargs) if e == target else e for e in self.rows]

    def test_two_orders(self):
        for mode in ("window", "late"):
            trace, rows = fixture(mode)
            result = check(trace, reversed(rows))
            self.assertEqual(result["mode"], mode)
            self.assertGreaterEqual(result["ticks"], idle_slots.IDLE_MS)
            self.assertLessEqual(result["release"], result["waiter_accept"])
            if mode == "window":
                self.assertLessEqual(result["read_cancel"], result["follow"])
                self.assertLessEqual(result["follow"], result["peek"])
                self.assertLessEqual(result["peek"], result["shutdown"])
            else:
                self.assertIsNone(result["peek"])
                self.assertLessEqual(result["close"], result["follow"])

    def test_send_completion_can_follow_peek(self):
        self.client["sent"] = self.event("peek").ns + 1
        check(self.trace, self.rows)

    def test_peek_must_match_one_complete_get_on_this_socket(self):
        peek = self.event("peek")
        for change in (dict(extra=0), dict(value=len(idle_slots.GET) - 1),
                       dict(port=self.waiter["port"]), dict(slot=1),
                       dict(ns=self.client["sends"][1] - 1),
                       dict(ns=self.event("shutdown").ns + 1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(self.trace, self.changed(peek, **change))
        for rows in (self.rows + [peek], [e for e in self.rows if e != peek]):
            with self.assertRaises(ValueError):
                check(self.trace, rows)

    def test_availability_and_claim_must_belong_to_the_same_wait(self):
        empty, claim = self.event("empty"), self.event("retire")
        for rows in (self.changed(empty, value=1), self.changed(empty, extra=empty.extra - 1),
                     self.changed(empty, ns=self.event("candidate").ns + 1),
                     self.changed(claim, name="reject", extra=-1),
                     self.rows + [replace(claim, name="resume")],
                     self.rows + [replace(claim, name="read", value=1)],
                     self.rows + [replace(claim, name="respond")]):
            with self.assertRaises(ValueError):
                check(self.trace, rows)

    def test_must_wait_for_cancel_or_close(self):
        for mode, gate in (("window", "read_cancel"), ("late", "close")):
            trace, rows = fixture(mode)
            own = [e for e in rows if e.port == trace["client"]["port"]]
            for offset in (-1, 0):
                trace["client"]["sends"][1] = timeline.one(own, gate).ns + offset
                with self.subTest(mode=mode, offset=offset), self.assertRaises(ValueError):
                    check(trace, rows)

    def test_ties_only_where_program_order_is_known(self):
        peek = self.event("peek")
        check(self.trace, self.changed(peek, ns=self.event("shutdown").ns))
        with self.assertRaises(ValueError):
            check(self.trace, self.changed(peek, ns=self.client["sends"][1]))
        mark = self.event("empty").extra
        idle = next(e for e in self.own if e.name == "idle" and e.value == mark)
        with self.assertRaises(ValueError):
            check(self.trace, self.rows + [replace(idle, name="resume")])

    def test_late_control_excludes_peek(self):
        trace, rows = fixture("late")
        with self.assertRaises(ValueError):
            check(trace, rows + [replace(self.event("peek"), port=trace["client"]["port"])])

    def test_client_clock_order(self):
        for eof in (self.client["sent"] - 1, self.waiter["received"] + 1, float("nan")):
            trace = dict(self.trace, client=dict(self.client, eof=eof))
            with self.subTest(eof=eof), self.assertRaises(ValueError):
                check(trace, self.rows)

    def test_waiter_needs_the_released_slot_and_a_reply(self):
        waiting = [e for e in self.rows if e.port == self.waiter["port"]]
        admit = timeline.one(waiting, "accept")
        dispatch = timeline.one(waiting, "respond")
        for rows in (self.changed(admit, ns=self.event("release").ns - 1),
                     self.changed(dispatch, ns=self.waiter["received"] + 1),
                     self.rows + [replace(admit, port=1, ns=self.event("release").ns)],
                     self.rows + [admit], [e for e in self.rows if e.name != "queued"],
                     [e for e in self.rows if e != self.event("release")]):
            with self.assertRaises(ValueError):
                check(self.trace, rows)

    def test_waiter_cannot_close_or_read_eof_before_dispatch(self):
        waiting = [e for e in self.rows if e.port == self.waiter["port"]]
        read = next(e for e in waiting if e.name == "read")
        for name in ("close", "release", "read"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(self.trace, self.rows + [replace(read, name=name, ns=read.ns - 1, value=0)])
        with self.assertRaises(ValueError):
            check(self.trace, self.changed(read, value=len(idle_slots.GET) + 1))
        check(self.trace, self.changed(read, value=1))

    def test_ready_requires_waiter(self):
        from tests.server.admission.cancel_window.run import check_ready
        rows = list(timeline.events(Path(__file__).with_name("fixtures") / "ready.log"))
        check_ready(rows)
        waiter = max((e for e in rows if e.name == "accept"), key=lambda e: e.ns)
        with self.assertRaises(ValueError):
            check_ready([e for e in rows if e.port != waiter.port])

    def test_slot_history_includes_startup_probe(self):
        probe = next(e for e in self.rows if e.name == "release")
        for rows in (self.changed(probe, ns=self.waiter["start"] + 25),
                     [e for e in self.rows if e != probe],
                     self.rows + [replace(probe, ns=self.event("accept").ns + 1)]):
            with self.assertRaises(ValueError):
                check(self.trace, rows)
        # The cancel callback can outlast ownership of the slot.
        check(self.trace, self.changed(self.event("cancelled"), ns=self.waiter["received"] + 1))

    def test_ready_requires_pressure_and_the_parked_stamp(self):
        from tests.server.admission.cancel_window.run import check_ready
        rows = list(timeline.events(Path(__file__).with_name("fixtures") / "ready.log"))
        skipped = timeline.one(rows, "readable")
        check_ready(reversed(rows))
        for altered in ([e for e in rows if e.name != "queued" or e.ns > skipped.ns],
                        [replace(e, extra=-2) if e == skipped else e for e in rows],
                        [replace(e, ns=skipped.ns - 1) if e.name == "shutdown" else e for e in rows]):
            with self.assertRaises(ValueError):
                check_ready(altered)
        for name in ("respond", "empty", "read_cancel", "cancelled", "shutdown", "close"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_ready([e for e in rows if e.port != skipped.port or e.name != name])

    def test_ready_rejects_other_slot_owners(self):
        from tests.server.admission.cancel_window.run import check_ready
        rows = list(timeline.events(Path(__file__).with_name("fixtures") / "ready.log"))
        skipped = timeline.one(rows, "readable")
        waiter = [e.port for e in rows if e.name == "accept"][-1]
        for port in (65536, skipped.port):
            with self.subTest(port=port), self.assertRaises(ValueError):
                check_ready([replace(e, port=port) if e.port == waiter else e for e in rows])
        with self.assertRaises(ValueError):
            check_ready(rows + [replace(skipped, name="accept", port=50112)])
