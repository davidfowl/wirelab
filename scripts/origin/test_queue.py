"""Offline controls for one full replacement queue across a service switch."""
from unittest import TestCase
from unittest.mock import patch

from . import queue


class QueueTests(TestCase):
    port = 8102

    def setUp(self):
        def reading(at, depth):
            return dict(listener=dict(port=self.port, fd=41, inode=55), sockets=66, fds=117,
                        active=64 + depth, queued=depth, ss_queued=depth, syn_recv=0,
                        backlog=1024, somaxconn=4096, ListenDrops=0, ListenOverflows=0,
                        soft=512, hard=512, began_ns=at, ended_ns=at + 1)

        self.data = dict(pid=73, client_nofile=[2048, 2048], grants=[100] * 64, finals=[200] * 64,
                         sent=1024, replies=list(range(1024)), full=4, queued=7, retained=13,
                         vacancy=14, answered=15, empty=18,
                         readings=[reading(2, 0), reading(5, 1024), reading(11, 1024), reading(16, 0)])
        self.step = dict(held=1, reload=8, helper_exit=9, first=10, fresh=19, queue=self.data)

    def test_replies_on_original_connections(self):
        queue.check(self.step, self.port)
        tags = self.data["replies"]
        for change in (dict(sent=1023), dict(grants=[100] * 63), dict(finals=[200] * 63 + [503]),
                       dict(replies=tags[:-1] + [0]), dict(replies=[False] + tags[1:]),
                       dict(client_nofile=[512, 2048]), dict(pid=True)):
            with patch.dict(self.data, change), self.assertRaises(ValueError):
                queue.check(self.step, self.port)

    def test_queue_before_and_after_loss(self):
        first, before, after, last = self.data["readings"]
        for row, change in ((first, dict(active=63)), (before, dict(ss_queued=1023)),
                            (after, dict(queued=1023)), (last, dict(queued=1)), (before, dict(backlog=0)),
                            (after["listener"], dict(inode=56)), (after, dict(sockets=65)),
                            (after, dict(soft=2048)), (first, dict(fds=449)), (before, dict(syn_recv=1)),
                            (last, dict(ListenDrops=1)), (last, dict(ListenOverflows=1))):
            with patch.dict(row, change), self.assertRaises(ValueError):
                queue.check(self.step, self.port)
        with self.assertRaises(ValueError):
            queue.check(self.step, self.port - 1)

    def test_timestamps_bracket_the_switch(self):
        first, before, after, last = self.data["readings"]
        for row, change in ((first, dict(began_ns=1)), (before, dict(ended_ns=9)),
                            (self.step, dict(helper_exit=8)), (self.step, dict(first=9)),
                            (after, dict(began_ns=9)), (self.data, dict(vacancy=13)),
                            (last, dict(began_ns=14)), (self.step, dict(fresh=18))):
            with patch.dict(row, change), self.assertRaises(ValueError):
                queue.check(self.step, self.port)
