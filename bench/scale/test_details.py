import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from bench.scale.details import Details, areas, difference, machine, per_request, snapshot
from bench.scale.summary import against, costs, details, medians


def state(switches, user=0, outgoing=0):
    one = dict(user=user, system=0, minor=0, major=0, threads=switches, peak_kib=1, files=3)
    return dict(at=0, server=[one], client=one, tcp=dict(OutSegs=outgoing), machine=dict(busy=0))


class DetailsTests(unittest.TestCase):
    def test_a_thread_that_ends_or_starts_cannot_make_sleeps_negative(self):
        seen = difference(state({"1": (10, 1), "2": (900, 5)}), state({"1": (15, 1), "3": (7, 2)}))["server"]
        self.assertEqual((seen["sleeps"], seen["preempted"]), (12, 2))
        self.assertEqual((seen["threads_started"], seen["threads_ended"]), (1, 1))

    def test_a_real_process(self):
        # It sleeps ten times, then works, then waits to be read.
        work = "import time\ninput()\nfor _ in range(10): time.sleep(.001)\nend=time.process_time()+.1\nwhile time.process_time()<end: pass\nprint('done',flush=True)\ninput()"
        with subprocess.Popen([sys.executable, "-c", work], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            observe = Details()
            time.sleep(.2)
            with observe([child.pid], os.getpid()):
                print(file=child.stdin, flush=True)
                self.assertEqual(child.stdout.readline(), "done\n")
            self.assertGreater(sum(areas(child.pid).values()), 1000)
            child.communicate("\n")
        server = observe.result["server"]
        self.assertGreaterEqual(server["sleeps"], 10)
        self.assertGreaterEqual(server["user"] + server["system"], 8)
        json.dumps(observe.result)

    def test_split_keeps_the_exact_total(self):
        before, after = state({"1": (0, 0)}), state({"1": (50, 0)}, user=3, outgoing=400)
        after["server"][0] = after["server"][0] | dict(system=1)
        row = per_request(dict(requests=100, cpu_us_per_request=8, details=difference(before, after)))
        self.assertEqual((row["user_us"], row["system_us"], row["sleeps"], row["segments"]), (6, 2, .5, 4))

    def test_machine_is_complete_enough_to_read_later(self):
        found = machine([__file__])
        self.assertEqual(len(found["files"][__file__]), 64)
        for name in ("kernel", "model", "memory_kib", "commit", "libc"):
            self.assertTrue(found[name], name)


class SummaryTests(unittest.TestCase):
    def folder(self, root, name, model, cpu):
        folder = root / name
        folder.mkdir()
        (folder / "machine.txt").write_text(f"Model name:   {model}\n")
        rows = [f"3 B,{t},{s},100,{c}" for t in (1, 2, 3) for s, c in (("nginx", 10), ("Blood", cpu))]
        (folder / "warm-small.csv").write_text("case,trial,server,rps,cpu_us_per_request\n" + "\n".join(rows) + "\n")
        return folder

    def test_earlier_runs_count_only_for_the_same_processor(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            now = self.folder(root, "now", "A", 9)
            earlier = [self.folder(root, "a1", "A", 6), self.folder(root, "a2", "A", 8), self.folder(root, "b", "B", 9)]
            text = against(medians([now]), medians(earlier))
            self.assertIn("**9.0** (6.0 to 8.0)", text)
            self.assertIn("| 3 B | 9.0 (6.0 to 9.0) |", against(medians([now]), medians([*earlier, self.folder(root, "a3", "A", 9)])))
            self.assertIn("A: no earlier run", against(medians([now]), medians(earlier[2:])))

    def test_runs_under_perf_stay_out_of_the_costs(self):
        with tempfile.TemporaryDirectory() as work:
            row = dict(case="3 B", server="Blood", requests=100, cpu_us_per_request=8,
                       details=difference(state({"1": (0, 0)}), state({"1": (50, 0)}, user=3)))
            lines = json.dumps(dict(machine={})) + "\n" + json.dumps(row) + "\n"
            Path(work, "warm-small.jsonl").write_text(lines)
            Path(work, "collect-small").mkdir()
            Path(work, "collect-small", "counts.jsonl").write_text(lines)
            found = details([work])
            self.assertEqual(list(found), [("warm", "3 B")])
            self.assertIn("| Times a server thread went to sleep | 0.50 |", costs(found))


if __name__ == "__main__":
    unittest.main()
