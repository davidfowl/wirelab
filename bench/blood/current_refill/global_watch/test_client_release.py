"""Show why the diagnostic must drop every duplicate before starting."""
from contextlib import ExitStack
from select import select
import socket
import unittest

from . import client_process as study, model


class ClientRelease(unittest.TestCase):
    def test_fork_order(self):
        model.check("safe", module="ClientRelease")
        for mode in ("parent", "sibling", "early"):
            model.check(mode, "closed = {1}", module="ClientRelease")

    def test_last_copy(self):
        # Keep every worker alive until the parent has checked for EOF.
        # Unlike ordinary process exit this cannot hide an inherited fd.
        for retain in (False, True):
            with self.subTest(retain=retain), ExitStack() as stack:
                listener = stack.enter_context(socket.socket())
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                clients, peers, rows = [], [], []
                for _ in range(8):
                    client = stack.enter_context(study.idle_slots.Client(listener.getsockname()[1]))
                    clients.append(client)
                    peer, _ = listener.accept()
                    peers.append(stack.enter_context(peer))
                    rows.append(dict(port=client.peer.getsockname()[1], sends=[0], replies=[0]))
                if retain:
                    extra = stack.enter_context(clients[0].peer.dup())
                trace = dict(clients=rows)
                ctx = study.get_context("fork")
                finished = ctx.Barrier(9, timeout=5)
                done = ctx.Event()

                def finish(index, client):
                    if retain:
                        extra.close()
                    client.close()
                    finished.wait()
                    if not done.wait(5):
                        raise TimeoutError("waiting for EOF check")
                    return index

                with study.Owners(trace, 9) as executor:
                    jobs = [executor.submit(finish, i, c) for i, c in enumerate(clients)]
                    try:
                        finished.wait()
                        for peer in peers[1:]:
                            peer.settimeout(1)
                            self.assertEqual(peer.recv(1), b"")
                        if retain:
                            self.assertFalse(select([peers[0]], [], [], 0)[0])
                            extra.close()
                        peers[0].settimeout(1)
                        self.assertEqual(peers[0].recv(1), b"")
                    finally:
                        done.set()
                    self.assertEqual([job.result() for job in jobs], list(range(8)))
