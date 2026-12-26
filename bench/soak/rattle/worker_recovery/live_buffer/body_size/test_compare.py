"""Keep the two body sizes distinguishable in the shared replay."""
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock, patch

from bench.soak import run
from ...report import read
from ...turnover.measure import PLAN, payloads, prepare
from ..capture import SLOTS, factory
from ..replay import summarize, verify_start
from .compare import SIZES, compare, plan

HERE = Path(__file__).parent
DIGEST = (HERE / "sha256").read_text().strip()


class Paired(unittest.TestCase):
    def test_payload_cache(self):
        large = payloads()
        small = payloads(SIZES["small"])
        self.assertIs(payloads(SIZES["large"]), large)
        for (a, x), (b, y) in zip(large, small, strict=True):
            self.assertEqual(len(a), 4 << 20)
            self.assertEqual(len(b), 4 << 10)
            self.assertEqual(a[:len(b)], b)
            self.assertNotEqual(x, y)
            self.assertEqual(run.checksum(b), y)

    def test_order(self):
        self.assertEqual(list(plan()), [(label, start) for start in range(6)
                                         for label in (("large", "small") if start % 2
                                                       else ("small", "large"))])

    def test_small_credit(self):
        path = HERE / "records/small"
        attempt = next(read(path, "attempts.csv"))
        parts = [[r for r in read(path, name + ".csv") if r["start"] == 0]
                 for name in ("samples", "waves", "uploads", "gets", "probes")]
        verify_start(0, attempt, *parts, size=SIZES["small"])
        with self.assertRaisesRegex(ValueError, "coverage"):
            verify_start(0, attempt, *parts)
        probe = parts[-1][0]
        # Incorrectly return the last byte of each grant before it arrives.
        for key in ("credit", "left"):
            probe[key] += SLOTS
        with self.assertRaisesRegex(ValueError, "wrong credit"):
            verify_start(0, attempt, *parts, size=SIZES["small"])

    def test_capacity_and_credit_are_different(self):
        def shrink(path, *, size):
            rows, probes = summarize(path, size=size)
            # The original growing-vector check only promises enough
            # capacity for the prefix. First-slice reservation promises all.
            probes[0]["slots"] = probes[0]["capacity"] = SLOTS * (size - 1)
            return rows, probes

        with patch(__package__ + ".compare.summarize", shrink):
            with self.assertRaisesRegex(ValueError, "wrong reservation"):
                compare(HERE / "records", DIGEST)

    def test_archives(self):
        for name in ("records", "review"):
            rows = compare(HERE / name, DIGEST)
            self.assertEqual(sum(row["served"] for row in rows.values()), 3888)
            for (label, _), row in rows.items():
                self.assertEqual(row["over"], 0)
                self.assertEqual(row["misses"], int(label == "small" or row["build"] == "free"))
                self.assertEqual(row["growth"] > 10, row["misses"] == 1)


class Framing(unittest.IsolatedAsyncioTestCase):
    async def test_grants(self):
        for name, scenario in PLAN.items():
            (kind, _, _), _ = prepare(name, 0, "baseline", scenario, None)
            header = b"Transfer-Encoding: chunked" if name.startswith("chunks") else b"Content-Length: 4194304"
            await self.check_header(kind, header)
        for size in SIZES.values():
            kind = factory(0, "control", None, Mock(), None, None, size=size)
            await self.check_header(kind, b"Content-Length: %d" % size)

    async def check_header(self, kind, header):
        peer = Mock(open=AsyncMock(), head=AsyncMock(return_value=(100, b"")))
        client = kind(0, 0)
        client.current = 0
        client.lanes = {peer: 0}
        await client.reserve(peer)
        peer.writer.write.assert_called_once_with(
            b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n" + header + b"\r\n\r\n")
