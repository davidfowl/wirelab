from collections import Counter
from copy import deepcopy
import gzip
import json
import unittest
from unittest.mock import patch

from . import replay, vacancy


def rows(name):
    with gzip.open(replay.HERE / f"{name}.jsonl.gz", "rt") as file:
        return list(map(json.loads, file))


class First(unittest.TestCase):
    def test_captures(self):
        builds = {"plain": "8ce80654ab7749edb3fc0b818ad5645bee048e56eb3ff6e81b1df8622e67c344",
                  "trace": "f7fa08e1f927d1ae3d9967df7475a74edfe85b4f871993227654b4c2db2b3ec0"}
        outcomes = Counter()
        for name, misses in (("first", 1), ("repeat", 2)):
            failed = []
            for row, point in zip(rows(name), replay.schedule(name == "repeat"), strict=True):
                self.assertEqual((row["case"], row["slots"], row["name"]), point)
                self.assertEqual(row["sha256"], builds[row["name"]])
                total, samples, floor = replay.audit(row)
                if row["case"] == "split":
                    self.assertGreaterEqual(floor, 10**9)
                    self.assertEqual(total[0] >= 10**9, row["slots"] == 8)
                    if row["slots"] == 8 and samples:
                        self.assertGreaterEqual(replay.charge(samples[0])[0], 10**9)
                else:
                    outcomes.update((end, how) for end, how, *_ in replay.returns(row))
                if not row["passed"]:
                    failed.append(row["error"])
            self.assertEqual(failed, ["a silent close"] * misses)
        self.assertEqual(outcomes, {("lost", "before wake"): 4, ("lost", "unknown at wake"): 2,
                                    ("noticed", "before target"): 3, ("noticed", "before wake"): 3})

    def test_cost_repeat(self):
        for row, point, count in zip(rows("cost"), replay.schedule(cost_only=True), (399, 389), strict=True):
            self.assertEqual((row["case"], row["slots"], row["name"]), point)
            total, samples, _ = replay.audit(row)
            self.assertEqual(len(total), count)
            self.assertTrue(row["passed"])
            self.assertLess(max(total), 10**9)
            self.assertEqual(replay.returns(row), [])

    def test_ambiguous_worker(self):
        row = rows("first")[1]
        place = row["trace"]["waiter"]["port"]
        stamp = next(t for k, _, t, p, *_ in row["events"] if k == "A" and p == place)
        i = next(i for i, e in enumerate(row["events"]) if e[0] == "W" and e[2] == stamp)
        missing = deepcopy(row)
        del missing["events"][i]
        with self.assertRaisesRegex(ValueError, "missing waiter visit"):
            replay.audit(missing)
        row["events"].insert(i, row["events"][i])
        with self.assertRaisesRegex(ValueError, "ambiguous visit"):
            replay.audit(row)

    def test_missing_cost_worker(self):
        row = rows("repeat")[4]
        del row["events"][next(i for i in range(len(row["events"])-1, -1, -1) if row["events"][i][0] == "W")]
        with self.assertRaisesRegex(ValueError, "missing first worker"):
            replay.audit(row)

    def test_early_accept(self):
        row = rows("first")[1]
        first = min(c["sends"][-1] for c in row["trace"]["clients"])
        event = next(e for e in row["events"] if e[0] == "A" and e[3] == row["trace"]["waiter"]["port"])
        event[-1] = first - 1
        with self.assertRaisesRegex(ValueError, "reused occupied place"):
            replay.audit(row)

    def test_service_charges_first_release_opportunity(self):
        # Time up to the first possible vacancy is already beyond the target.
        limit = vacancy.LIMIT_NS
        first = limit + 100
        waiter = dict(start=1, connected=2, sent=3, received=first + limit - 1)
        sends = [first + 30] * 7 + [first]
        service = vacancy.split_service(waiter, sends)
        self.assertEqual(service, limit - 1)
        with patch("builtins.print") as log:
            vacancy.check_service(waiter["received"] - 1, service)
            self.assertIn("missed", log.call_args.args[0])
            # Starting at the last owner, or resetting at accept, would pass.
            waiter["received"] += 1
            with self.assertRaisesRegex(ValueError, "post-capacity"):
                vacancy.check_service(waiter["received"] - 1, vacancy.split_service(waiter, sends))
            # A ninth slot, like an idle peer, charges the original clock.
            with self.assertRaisesRegex(ValueError, "post-capacity"):
                vacancy.check_service(limit, limit)

    def test_service_requires_all_owners_and_queued_request(self):
        waiter = dict(start=1, connected=2, sent=3, received=50)
        for stamps in ([4] * 7, [4] * 7 + [None], [2] * 8, [51] * 8):
            with self.assertRaises(ValueError):
                vacancy.split_service(waiter, stamps)

    def test_verify_before_reconnect(self):
        # The final reply was checked before the TCP reconnect. The loop
        # clock includes the handshake, so a new accept can precede it.
        owner = dict(sends=[1, 2], verified=[3], replies=[2, 5])
        self.assertEqual(replay.final_reply(owner), 3)
        for invalid in ([], [1], [6]):
            with self.assertRaises(ValueError):
                replay.final_reply(dict(owner, verified=invalid))
        del owner["verified"]
        self.assertEqual(replay.final_reply(owner), 5)

    def test_vacancy_order(self):
        # Add a synthetic release to the archived trace. Its true time
        # was not recorded. Test the bounds and accounting only.
        row = rows("first")[1]
        for event in row["events"]:
            if event[0] == "A":
                event.append(0)
        waiter = row["trace"]["waiter"]
        first = min(c["sends"][-1] for c in row["trace"]["clients"])
        accept = next(e for e in row["events"] if e[0] == "A" and e[3] == waiter["port"])
        accept[-1] = (first + accept[-2]) // 2
        parts = vacancy.account(row)
        self.assertEqual(parts["total"], waiter["received"] - waiter["start"])
        self.assertEqual(parts["total"], sum(parts[name] for name in
                         ("occupied", "free_to_accept", "accept_to_worker", "worker_to_receipt")))
        for invalid in (first - 1, accept[-2] + 1):
            accept[-1] = invalid
            with self.assertRaisesRegex(ValueError, "unordered clock"):
                vacancy.account(row)

    def test_causality(self):
        row = rows("first")[1]
        visit = next(e for e in row["events"] if e[0] == "W")
        visit[-1] = visit[2] - 1
        with self.assertRaisesRegex(ValueError, "unordered clock"):
            replay.audit(row)

    def test_client_verdict(self):
        row = rows("repeat")[-1]
        row["passed"] = True
        with self.assertRaisesRegex(ValueError, "incorrect verdict"):
            replay.audit(row)

    def test_decomposition(self):
        # Write completed before, during and after the accept bracket.
        cases = [(1, sent, 3, 5, 6, 9) for sent in (2, 3, 4, 5, 7)]
        replay.compare(cases)
        # Time through accept includes client work. Charging all of
        # it to the wait after writing must disagree with the proof.
        with patch.object(replay, "charge", return_value=(4, 4, 1, 3)):
            with self.assertRaisesRegex(ValueError, "Lean disagrees"):
                replay.compare(cases)

    def test_client_sleep_bounds(self):
        row = rows("first")[-1]
        for end, how, late, send, write in replay.returns(row):
            if end == "lost":
                self.assertEqual(how, "before wake")
                self.assertGreater(late, 600_000_000)
                self.assertLess(send, 1_000_000)
                self.assertGreater(write, 0)
            else:
                self.assertIsNone(send)
                self.assertIsNone(write)

    def test_protected_slots(self):
        data = [r["trace"] for name in ("first", "repeat") for r in rows(name)
                if r["case"] == "split" and r["slots"] == 8]
        budgets = [replay.split_budget(t) for t in data]
        self.assertEqual([b["sleep_only"] for b in budgets],
                         [1003299654, 999229241, 983337208, 613223666])
        for trace, b in zip(data, budgets, strict=True):
            waiter = trace["waiter"]
            self.assertLess(b["margin"], 0)
            self.assertLessEqual(b["sleep_only"], b["first_suffix"])
            self.assertEqual(b["first_suffix"] + b["after_suffix"], waiter["received"] - waiter["start"])

        # Delay every client after its final reply. None of that sleep
        # affects when the first protected slot could become available.
        for client in data[0]["clients"]:
            client["sleep"][-1][-1] += 10**9
        self.assertEqual(replay.split_budget(data[0]), budgets[0])
        data[0]["clients"][0]["reconnected"] = [[1, 42]]
        with self.assertRaisesRegex(ValueError, "owner changed"):
            replay.split_budget(data[0])

    def test_receipt_projection(self):
        # Give all the recorded exchanges exact, synthetic receive times.
        # Only one owner can donate a slot. Totals across peers cannot be added.
        t = next(r["trace"] for r in rows("first") if r["case"] == "split" and r["slots"] == 8)
        w = t["waiter"]
        t.update(start_ns=1, before=(1, 1, 1), packets={w["port"]: [w["received"]]})
        end = max(w["received"], *(c["sleep"][-1][-1] for c in t["clients"]))
        t.update(end_ns=end, after=(end, end, end))
        for c in t["clients"]:
            t["packets"][c["port"]] = c["replies"].copy()
            for _, port in c.get("reconnected", []):
                t["packets"][port] = []

        b, samples = replay.receipt_budget(t)
        self.assertEqual(len(samples), 39)
        self.assertEqual(b["send_to_stamp"], (b["exchanges"],) * 2)
        self.assertEqual(b["stamp_to_verified"], (0, 0))
        for c in t["clients"]:
            t["packets"][c["port"]] = c["sends"].copy()
        b, _ = replay.receipt_budget(t)
        self.assertEqual(b["instant_receipt_floor"], b["first_suffix"])
        self.assertEqual(b["stamp_to_verified"], (b["exchanges"],) * 2)
        # Stamped Reader opens an empty replacement after a final close.
        # A stamp on that socket would invalidate this accounting.
        c = t["clients"][0]
        c.setdefault("reconnected", []).append([40, 42])
        t["packets"][42] = [end]
        with self.assertRaisesRegex(ValueError, "replacement traffic"):
            replay.receipt_budget(t)
