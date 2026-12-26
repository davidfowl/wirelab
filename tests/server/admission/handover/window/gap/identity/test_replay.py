"""Check fixed evidence, then challenge which socket the trace belongs to."""
from collections import Counter
from copy import deepcopy
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import cost
from .replay import HERE, MS, clients, records, replay, workers


class Identity(unittest.TestCase):
    def test_evidence(self):
        rows, selections = replay()
        self.assertEqual((len(rows), selections), (96, 70))
        self.assertTrue(all(r["waiter_ok"] for _, _, r in rows))
        failed = Counter((name, p, r["delay_ms"], r.get("pause_ms", 0))
                         for name, p, r in rows if not r["passed"])
        self.assertEqual(failed, {
            ("identity", "current", 350, 0): 8, ("identity", "current", 400, 0): 8,
            ("identity", "current", 550, 0): 8, ("identity", "gap", 550, 0): 7,
            ("shifted", "current", 550, 0): 8, ("shifted", "current", 550, 200): 8,
            ("shifted", "gap", 550, 0): 8,
        })
        late_idle = early_client_read = 0
        for _, policy, r in rows:
            if not r["passed"]:
                self.assertLess(r["received_ns"], r["target_ns"])
            if "events" not in r:
                continue

            def stamps(role, event):
                return [t for t, _, k, n, _ in r["events"] if k == role and n == event]

            early_client_read += r["received_ns"] < stamps(10, "reply")[0]
            low, high = stamps(1, "reply")[-1], stamps(1, "leave")[0]
            late_idle += any(
                low < t < stamps(8, "admit")[1] for t in stamps(8, "idle"))
            if not r["passed"]:
                self.assertLess(stamps(2, "retire")[0], r["target_ns"])
            if policy == "gap" and r["delay_ms"]:
                # Check Return.allBlocked at handler entry or
                # Return.allEligible at the scheduled wake in a lost run.
                mine = stamps(2, "idle")[-1]
                now = stamps(2, "admit")[1] if r["passed"] else r["target_ns"]
                self.assertLess(now, mine + 700 * MS)
                if r["passed"]:
                    self.assertLess(now, low + 400 * MS)
                else:
                    self.assertGreaterEqual(now, high + 400 * MS)
        self.assertEqual(late_idle, 9)
        self.assertEqual(early_client_read, 17)

    def test_send_and_admission(self):
        r = records(HERE, "identity")[1]["waves"][1]
        [admit] = [t for t, _, role, name, _ in r["events"] if role == 10 and name == "admit"]
        # A preempted sender can finish sendall after the handler runs.
        r["sent_ns"] = admit + 20
        clients(r)
        workers(r)
        # The client has yet to start sendall. Client timestamps alone
        # look fine, but the two actors cannot have produced this trace.
        r["connected_ns"] = admit + 10
        clients(r)
        with self.assertRaisesRegex(ValueError, "unordered clock"):
            workers(r)

    def test_idle_after_second_admission(self):
        r = records(HERE, "identity")[2]["waves"][1]
        events = r["events"]
        [index] = [j for j, e in enumerate(events) if e[2:] == [2, "admit", 2]]
        ns, slot = events[index][:2]
        events.insert(index + 1, [ns, slot, 2, "idle", ns])
        with self.assertRaisesRegex(ValueError, "extra idle on peer 2"):
            workers(r)

    def test_wrong_connection(self):
        original = records(HERE, "identity")[1]["waves"][1]
        for edit in ("foreign event", "wrong replacement", "partial request", "wrong interval"):
            r = deepcopy(original)
            events = r["events"]
            if edit == "foreign event":
                next(e for e in events if e[3] == "retire")[2] = 3
            if edit == "wrong replacement":
                # Swap complete lifetimes including accept labels.
                for e in events:
                    if e[2] in (9, 10):
                        e[2] = 19 - e[2]
                        if e[3] == "accept":
                            e[4] = e[2]
            if edit == "partial request":
                r["resume_ns"] = r["checked"][0]
            if edit == "wrong interval":
                next(e for e in events if e[3] == "probe")[4] += 1
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                workers(r)
        for edit in (dict(passed=True), dict(waiter_ok=False), dict(reuse_send_ns=original["sent_ns"])):
            with self.assertRaises(ValueError):
                clients(dict(original, **edit))

    def test_mixed_traffic(self):
        # Use the same plain binaries as the socket experiment.
        builds = {r["policy"]: (r["sha256"], r["cpu"]) for r in records(HERE, "identity")
                  if r["kind"] == "plain"}
        rows = records(HERE, "cost")
        for r, point in zip(rows, cost.ORDER, strict=True):
            self.assertEqual((r["seed"], r["policy"]), point)
            self.assertEqual((r["sha256"], r["cpu"]), builds[r["policy"]])
            self.assertEqual(r["error"], cost.verdict(r))
            self.assertIsNone(r["error"])
            self.assertEqual(r["done"], [320] * 16)
            self.assertEqual(r["admission"]["count"] + r["reply"]["count"], sum(r["done"]))
            self.assertEqual(r["admission"]["count"] + r["lost_new"], 16 + r["reconnects"])
            self.assertEqual(r["reconnects"], r["announced"] - r["last_announced"]
                             + r["noticed"] + r["lost"] + r["lost_new"])
            self.assertTrue(0 <= r["last_announced"] <= 16)
            for k in ("admission", "reply"):
                self.assertTrue(0 < r[k]["p99_ms"] <= r[k]["max_ms"])
            for k in ("elapsed_ns", "server_ns", "client_ns", "before_kib", "after_kib", "peak_kib"):
                self.assertGreater(r[k], 0)
        self.assertEqual(cost.verdict(dict(rows[0], done=[319] + [320] * 15)), "incomplete client")
        self.assertEqual(cost.verdict(dict(rows[0], elapsed_ns=60 * 10**9)), "over time")
        self.assertIsNotNone(cost.verdict(dict(rows[0], lost=1)))

    def test_lean(self):
        # Both imported experiments also have standalone command lines.
        with TemporaryDirectory() as tmp:
            env = dict(os.environ, LEAN_PATH=tmp)
            lean = ["lean", "-DwarningAsError=true"]
            for module in (HERE.parents[1] / "Window.lean", HERE.parent / "Gap.lean"):
                source, _ = module.read_text().split("\ndef main ")
                (Path(tmp) / module.name).write_text(source)
                subprocess.run([*lean, "-o", module.stem + ".olean", module.name],
                               check=True, cwd=tmp, env=env, timeout=60)
            subprocess.run([*lean, HERE.resolve() / "Return.lean"], check=True, cwd=tmp, env=env, timeout=60)
