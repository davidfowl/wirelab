"""Exercise the candidate's recursive startup with native forks and joins."""
import json
from pathlib import Path
import subprocess
import unittest

from . import parent_watch, queue_probe, reply_spare, test_storage
from ..switch_build import change

HERE = Path(__file__).parent


def fixture():
    src = parent_watch.caller(reply_spare.workers(test_storage.original("shutdown")))
    root = "room_workers(listener, options, app, control, budget, 0, options.workers.to_u64())"
    if src.count(root) != 1:
        raise ValueError("worker range")
    body = src.split("priv fn room_workers<")[1].split("    while true {")[0]
    body = body[body.index("    if count > 1"):]
    vectors = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                       HERE / "ParentWatch.lean"], text=True).splitlines()
    if len(vectors) != 8:
        raise ValueError("workers")
    cases = "".join("        verify(" + line.replace(" ", ", ") + ")\n" for line in vectors)
    # Keep the fork and join, instrument the start call in place and
    # replace the service loop with one atomic increment per leaf.
    return """
priv struct Options { workers: u16 }
priv struct Probe {
    starts: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),
    leaves: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),
    founder: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(99),
    thread: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),
}

priv fn room_workers<H: ?Discard + std.Shareable>(listener: Probe, options: Options, app: H, control: u64,
    budget: u64, index: u64, count: u64) needs { std.tasks.Tasks } {
""" + change(body, "start_watch(listener, options)", """
        let _ = listener.starts.fetch_add(1, .SeqCst)
        listener.founder.store(index, .SeqCst)
        listener.thread.store(std.perf.thread_id(), .SeqCst)
    """) + """
    let _ = listener.leaves.fetch_add(1, .SeqCst)
}

priv fn verify(n: u16, expected: u64) needs { std.tasks.Tasks } {
    let options = Options { workers: n }
    let listener = Probe {}
    let tid = std.perf.thread_id()
    let app: u64 = 0
    let control: u64 = 0
    let budget: u64 = 0
    """ + root + """
    assert listener.leaves.load(.SeqCst) == n.to_u64()
    assert listener.starts.load(.SeqCst) == 1
    assert listener.founder.load(.SeqCst) == expected
    assert listener.thread.load(.SeqCst) == tid
}

test "caller starts the watch" {
    provide { std.sys.Host, std.tasks.PoolTasks } {
""" + cases + "    }\n}\n"


class ParentWatch(unittest.TestCase):
    def test_native_startup(self):
        code = fixture()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new, target in (
            ("index + 1 == options.workers.to_u64()", "index == 0", "founder"),
            ("index + 1 == options.workers.to_u64()", "index == 0 || index + 1 == options.workers.to_u64()", "starts"),
            ("count - count / 2)", "count / 2)", "leaves"),
        ):
            with self.subTest(new=new):
                broken = change(code, old, new)
                status, log = test_storage.native(broken)
                self.assertEqual(status, 1, log)
                self.assertIn("assertion_failed in wire:verify", log)
                line, = (i for i, t in enumerate(broken.splitlines(), 1)
                         if f"assert listener.{target}." in t)
                self.assertIn(f"scratch.blood:{line}", log)

    def test_tcp_info(self):
        # Native-endian Linux tcp_info layout. Include a distinct count
        # in the neighboring retrans field so an offset error is visible.
        import struct
        raw = bytearray(104)
        raw[0] = 10
        for off, n in ((24, 129), (28, 128), (36, 11), (100, 1)):
            struct.pack_into("=I", raw, off, n)
        self.assertEqual(queue_probe.INFO.unpack(raw), (10, 129, 128, 1))

    def test_queue_traces(self):
        stalls = []
        at_limit = 0
        for reverse in (False, True):
            path = HERE / ("parent-queue-reverse.jsonl" if reverse else "parent-queue.jsonl")
            rows = map(json.loads, path.read_text().splitlines())
            for r, case in zip(rows, queue_probe.plan(reverse), strict=True):
                number, longest, _, fresh, events = queue_probe.review(r, *case)
                self.assertLess(fresh, 10**9)
                for i, (before, _, retries, after, _) in enumerate(r["tcp"], 1):
                    at_limit += before == 128
                    a, b = r["connect"][i-1]
                    self.assertEqual(before == 129, b-a >= 10**9)
                    self.assertEqual(retries, int(b-a >= 10**9))
                if events:
                    self.assertEqual(number, 130)
                    self.assertGreaterEqual(longest, 10**9)
                    self.assertEqual([e[:4] for e in events], [(130, 129, 1, 0)])
                    stalls.append((reverse, *case))
        self.assertEqual(at_limit, 5)
        self.assertEqual(stalls, [(False, "armed", 2, 0), (True, "armed", 2, 0),
                                  (True, "parent", 1, 0), (True, "armed", 1, 0)])
        r["tcp"][0][-1] = r["connect"][1][0] + 1
        with self.assertRaisesRegex(ValueError, "sampling window"):
            queue_probe.review(r, *case)

    def test_split(self):
        from . import cutoff, test_close_paths, vacancy_gate
        rows = list(test_close_paths.orders(dict(parent=vacancy_gate.PARENT)))
        self.assertEqual(len(rows), 24)
        self.assertEqual([sum(r["passed"] for r, _ in order)
                          for order in (rows[:12], rows[12:])], [10, 2])
        lost = []
        for r, traced in rows:
            if traced and not r["passed"]:
                self.assertEqual(test_close_paths.classify(r), "no timely attempt")
                lost.append(cutoff.inspect(r)[1])
        self.assertEqual(lost, [35, 40, 6, 21, 33, 39])
