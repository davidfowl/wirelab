"""The baseline is always the denominator, including when the trial runs first."""
from contextlib import redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .report import report


class PairTest(unittest.TestCase):
    def test_direction_and_denominator(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            samples = ["pair,engine,case,build,n,cpu_ns,rss_kib,private_dirty_kib,p99_us,signature"]
            for pair in range(6):
                builds = ["before,1,100,80,50,10", "after,1,80,100,50,9"]
                for build in reversed(builds) if pair % 2 else builds:
                    samples.append(f"{pair},test,small,{build},ok")
            path.write_text("\n".join(samples))
            with redirect_stdout(io.StringIO()) as summary:
                report(path, ["test"], ["small"], 1)
            self.assertIn("cpu_ns 100.0→80.0 (-20.0%, 6/6)", summary.getvalue())
            self.assertIn("rss_kib 80.0→100.0 (+25.0%, 0/6)", summary.getvalue())
