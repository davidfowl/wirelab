import json
from pathlib import Path
import socket
import unittest
from unittest.mock import Mock

from .capture import details
from .observer import validate
from .receive import Receiver, split, timestamp, STAMP, TIMESPEC


def aux(ns):
    return [(socket.SOL_SOCKET, STAMP, TIMESPEC.pack(0, ns))]


class ReceiveTest(unittest.TestCase):
    def test_nonempty_reads_replace_timestamp_and_eof_preserves_it(self):
        peer = Mock()
        peer.recvmsg_into.side_effect = [(1, aux(10), 0, None), (2, aux(20), 0, None),
                                         (0, aux(30), 0, None)]
        reader = Receiver(peer)
        for size, expected in ((1, 10), (2, 20), (0, 20)):
            self.assertEqual(reader.readinto(bytearray(3)), size)
            self.assertEqual(reader.last[0], expected)

    def test_reject_untrustworthy_timing(self):
        for records in ([], aux(1) * 2, aux(-1), aux(10**9), [(socket.SOL_SOCKET, STAMP, b"")]):
            with self.assertRaises(ValueError):
                timestamp(records, 0)
        for flag in (socket.MSG_TRUNC, socket.MSG_CTRUNC):
            with self.assertRaises(ValueError):
                timestamp(aux(1), flag)
        self.assertEqual(split(0, (10, 100, 11), (120, (40, 130, 41)), 60), (60, 10, 20, 10, 20))
        for last in (None, (99, (40, 130, 41)), (135, (40, 130, 41)), (120, (40, 3000, 41))):
            with self.assertRaises(ValueError):
                split(0, (10, 100, 11), last, 60)

    def test_tail_keeps_whole_requests(self):
        rows = [(i, 0, i, 0, 0) for i in range(1, 4097)]
        lanes = [rows[i:i+1024] for i in range(0, 4096, 1024)]
        result = details(lanes, dict(p50_ns=2048, p99_ns=4056))
        self.assertEqual(result["tail"][-1], [4055, 4056, 0, 4056, 0, 0])
        self.assertEqual(len(result["tail"]), 41)
        with self.assertRaises(ValueError):
            details(lanes, dict(p50_ns=2048, p99_ns=4055))

    def test_delay_must_be_visible_in_both_phases(self):
        folder = Path(__file__).parent / "results"
        control = json.loads((folder / "control.json").read_text())["control"]
        ordinary = list(map(json.loads, (folder / "ordinary.jsonl").read_text().splitlines()))
        validate(control, ordinary)
        with self.assertRaises(ValueError):
            validate(control, ordinary[:-1])
        for index in (3, 4):
            bad = control["sample"].copy()
            bad[2] += bad[index]
            bad[index] = 0
            with self.assertRaises(ValueError):
                validate(dict(control, sample=bad), ordinary)
