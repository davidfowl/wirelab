"""Synthetic kernel table walks using the original rooms.peers check."""
from unittest import TestCase
from unittest.mock import MagicMock, patch

from . import demand, snapshot


def row(client, inode, state="01", server=8000):
    return f"0: 0100007F:{server:04X} 0100007F:{client:04X} {state} 0 0 0 0 0 {inode}\n"


CLIENTS = set(range(10000, 10000 + demand.rooms.OPEN))
COMPLETE = "header\n" + "".join(row(p, p) for p in sorted(CLIENTS))


class Snapshot(TestCase):
    def inspect(self, *tables):
        root = MagicMock()
        read = (root / "net/tcp").read_text
        read.side_effect = tables
        original = demand.rooms.peers

        def exercise():
            for _ in range(2):
                result = demand.rooms.peers(root, 8000, CLIENTS)
            return result

        with patch.object(snapshot, "_trial", exercise), \
                patch.object(snapshot, "monotonic_ns", side_effect=[100, 132]), \
                patch.object(demand, "trial", snapshot.trial):
            result = demand.trial()
        self.assertIs(original, demand.rooms.peers)
        self.assertEqual(read.call_count, len(tables))
        return result

    def test_success_unchanged(self):
        with patch.object(snapshot, "_counts", side_effect=AssertionError):
            self.assertEqual(self.inspect(COMPLETE, COMPLETE),
                             {f"socket:[{p}]": p for p in CLIENTS})

    def test_warmup_miss(self):
        incomplete = COMPLETE.rsplit("\n", 2)[0]
        result = self.inspect(incomplete)
        self.assertEqual(result, dict(failure="ValueError('established connections')",
                                      snapshot=dict(phase="after_warmup", elapsed_ns=32,
                                                    expected=1000, rows=999, states={"01": 999},
                                                    established=999, unique_inodes=999,
                                                    unique_ports=999)))
        with self.assertRaisesRegex(ValueError, "established connections"):
            demand.validate(result, 1, 4, "single")

    def test_final_collision_and_state_filter(self):
        collision = COMPLETE.replace(" 10001\n", " 10000\n")
        table = collision + row(10003, 0, "08") + row(10005, 0, "06")
        table += row(20000, 7) + row(10000, 8, server=8001)
        table += row(10009, 9).replace("0100007F:", "0200007F:")
        result = self.inspect(COMPLETE, table)
        self.assertEqual(result["snapshot"], dict(
            phase="after_waves", elapsed_ns=32, expected=1000, rows=1002,
            states={"01": 1000, "08": 1, "06": 1}, established=1000,
            unique_inodes=999, unique_ports=1000))

    def test_failure_outside_peers_propagates(self):
        for reason in ("established connections", "missing owner"):
            with patch.object(snapshot, "_trial", side_effect=ValueError(reason)):
                with self.assertRaisesRegex(ValueError, reason):
                    snapshot.trial()
