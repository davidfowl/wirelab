"""A quiet proxy after shutdown cannot stand in for a recovered service."""
import asyncio
import json
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from .. import run
from . import continuous, recovery, replay
from .replay import SECOND

IDLE = dict(sockets=1, queued=0, active=0, pending_bytes=0)
OFFERS = dict(seconds=30, lanes=[dict(turns=[[0, "checked", 29 * SECOND, 31 * SECOND]])])


def settled(seconds):
    end = seconds * SECOND
    return dict(baseline=IDLE, first=IDLE, last=IDLE, free=run.BUDGET,
                tail_ns=end + SECOND, get_ns=end + 2 * SECOND,
                credit_ns=end + 3 * SECOND, observed_ns=end + 5 * SECOND)


class Recovery(TestCase):
    def test_service_can_recover_after_a_failed_workload(self):
        for app in ("csharp", "blood", "rattle"):
            path = Path(__file__).with_name("recovery") / f"{app}.jsonl"
            record, summary = map(json.loads, path.read_text().splitlines())
            offers = record["offers"]
            with self.subTest(app=app):
                self.assertEqual(replay.check(offers), summary["timing"])
                self.assertIsNone(recovery.check(summary["recovery"], offers))
                if app == "rattle":
                    with self.assertRaisesRegex(ValueError, "incomplete proxy comparison"):
                        continuous.review(path, 200)
                else:
                    self.assertIn("driver reported errors", continuous.review(path, 200))

    def test_time_spent_finishing_requests_counts(self):
        row = settled(30)
        self.assertIsNone(recovery.check(row, OFFERS))
        row["observed_ns"] += 1
        self.assertEqual(recovery.check(row, OFFERS), "recovery exceeded five seconds")
        row["tail_ns"] = 30 * SECOND
        with self.assertRaises(ValueError):
            recovery.check(row, OFFERS)

    def test_observed_deadline_and_incomplete_data(self):
        row = dict(tail_ns=31 * SECOND, expired_ns=35 * SECOND)
        self.assertEqual(recovery.check(row, OFFERS), "recovery deadline expired")
        row["expired_ns"] -= 1
        with self.assertRaises(ValueError):
            recovery.check(row, OFFERS)
        for field in ("baseline", "get_ns", "free", "credit_ns", "observed_ns", "last"):
            with self.subTest(field=field), self.assertRaises(KeyError):
                row = settled(30)
                del row[field]
                recovery.check(row, OFFERS)

    def test_each_resource_has_to_return(self):
        row = settled(30)
        for key in IDLE:
            with self.subTest(key=key):
                row["last"] = dict(IDLE, **{key: IDLE[key] + 1})
                self.assertEqual(recovery.check(row, OFFERS), "origin still occupied")
                del row["last"][key]
                with self.assertRaises(KeyError):
                    recovery.check(row, OFFERS)
        self.assertTrue(recovery.check(dict(settled(30), free=run.BUDGET - 1), OFFERS))


class Observer(IsolatedAsyncioTestCase):
    async def test_single_get_before_credit_and_socket_checks(self):
        peer = Mock(get=AsyncMock())
        traffic = Mock(port=8000, start_ns=0, peer_type=Mock(return_value=peer))
        row = dict(baseline=IDLE)
        busy = dict(IDLE, active=1)
        with patch.object(recovery, "credit", AsyncMock(return_value=run.BUDGET)), \
                patch.object(recovery, "monotonic_ns", return_value=31 * SECOND), \
                patch.object(recovery.sockets, "snapshot", side_effect=[busy, IDLE]):
            await recovery.observe(traffic, 30, 1, 7000, row)
        peer.get.assert_awaited_once_with(b"/echo?recovered", b"?recovered")
        peer.close.assert_called_once()
        self.assertEqual(row["first"], busy)
        self.assertIsNone(recovery.check(row, OFFERS))

    async def test_baseline_waits_for_the_readiness_socket(self):
        # Seen on C#: the connection is gone and its descriptor is still open.
        busy, closing = dict(IDLE, active=1, sockets=IDLE["sockets"] + 1), dict(IDLE, sockets=IDLE["sockets"] + 1)
        samples = [busy, closing, *[IDLE] * recovery.BASELINE_SAMPLES]
        with patch.object(recovery.sockets, "snapshot", side_effect=samples) as scan, \
                patch.object(recovery.asyncio, "sleep", AsyncMock()):
            self.assertEqual(await recovery.baseline(1, 7000), IDLE)
        self.assertEqual(scan.call_count, len(samples))

    async def test_credit_requires_full_final_reply(self):
        for data in (b"200 OK\r\nContent-Length: 1\r\n\r\n22", b"503 Busy\r\nContent-Length: 1\r\n\r\n0"):
            peer = run.Peer(None)
            peer.reader, peer.writer = asyncio.StreamReader(), Mock()
            peer.reader.feed_data(b"HTTP/1.1 " + data)
            peer.reader.feed_eof()
            with patch.object(run, "Peer", return_value=peer), self.assertRaises(ValueError):
                await recovery.credit(None)
