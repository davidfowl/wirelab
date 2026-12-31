"""Exercise the host handoff offline, including a missing or stale driver."""
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from . import channel, host


class Host(TestCase):
    def test_wrong_trial_and_wrong_step(self):
        for kind, digest in (("tail", "b"), ("ready", "a")):
            reader = BytesIO()
            channel.send(reader, kind=kind, plan_sha256=digest)
            reader.seek(0)
            with self.assertRaisesRegex(ValueError, "expected tail"):
                host.receive(reader, "tail", "a")

    def test_truncated_or_oversized(self):
        with patch.object(channel, "MAX_BYTES", 10):
            for raw in (b"", b"{}", b"[]\n", b'{"k":1234}\n'):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    channel.read(BytesIO(raw))
            with self.assertRaises(ValueError):
                channel.send(BytesIO(), k=1234)

    def test_changed_clock_reply(self):
        for changes in (dict(send_ns=2), dict(stamp_ns=2)):
            reader = BytesIO()
            channel.send(reader, kind="ping", send_ns=10)
            channel.send(reader, **(dict(kind="exchange", send_ns=10, stamp_ns=20, receive_ns=30) | changes))
            reader.seek(0)
            with patch.object(host, "monotonic_ns", return_value=20), self.assertRaisesRegex(ValueError, "exchange"):
                host.prepare(reader, BytesIO(), None, None, None)
