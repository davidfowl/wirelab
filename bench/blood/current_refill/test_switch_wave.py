"""Check the client protocol on stand-ins. No listeners or real sleeps."""
from pathlib import Path
from tempfile import TemporaryFile
from unittest import TestCase
from unittest.mock import MagicMock, patch

from . import switch_wave as wave

GET, MS = wave.GET, wave.MS


class SwitchWave(TestCase):
    def test_partial_line_and_old_notice(self):
        with TemporaryFile() as out:
            out.write(b"N 101 0 1 4 83 0\nR 200 105 2 5 90 1\nN 210 105 2 5 90")
            out.flush()
            self.assertEqual(len(wave.marks(out, live=True)), 2)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                wave.marks(out)
            with patch.object(wave, "monotonic_ns", side_effect=[1, 1_000_000_001]):
                with self.assertRaisesRegex(ValueError, "missing post-handover"):
                    wave.prefix(MagicMock(), {"marked": True}, out)
            out.write(b" 1\n")
            out.flush()
            self.assertEqual(wave.marks(out)[-1], ["N", 210, 105, 2, 5, 90, 1])

    def simulate(self, *, swap=True, marked=True, elapsed=.99, lost=False):
        peers = [MagicMock() for _ in range(9)]
        for peer in peers:
            peer.__enter__.return_value = peer
            peer.get.return_value = {}
        donor, a, b = peers[:3]
        donor.get.side_effect = [{}, {"Connection": "close"}]
        a.reader.read.return_value = b""
        b.reply.return_value = {"Connection": "close"}
        if lost:
            b.reply.side_effect = ConnectionResetError()
        app = Path(__file__)

        def listener(program, output):
            if marked:
                output.write(b"N 200 105 2 5 90 1\n")
                output.flush()
            process = MagicMock(args=[program, "port", "0", "8"])
            result = MagicMock()
            result.__enter__.return_value = (process, 1234)
            return result

        def waiter(port, trace):
            trace.update(start=1, connected=2, sent=3, received=1 + round(elapsed * 1e9), port=1234)
            return elapsed

        with patch.object(wave, "listener", listener), patch.object(wave, "Client", side_effect=peers), \
                patch.object(wave, "admitted", waiter), patch.object(wave, "sleep"), \
                patch.object(wave, "select", return_value=([a.peer], [], [])), \
                patch("tests.server.admission.handover.window.reuse.sleep"):
            row = wave.run(app, swap, marked=marked)
        self.assertNotIn("failure", row)
        self.assertEqual(len(row["starts"]), 10)
        self.assertEqual(row["checked"], 7)
        self.assertEqual(len(row["checks_ns"]), 7)
        self.assertNotIn("port", row)
        ninth = peers[-1]
        ninth.peer.sendall.assert_called_once_with(GET[:len(GET)//2])
        ninth.get.assert_called_once_with(GET[len(GET)//2:])
        return row, a, b

    def test_original_sockets(self):
        row, a, b = self.simulate()
        self.assertTrue(row["passed"])
        self.assertEqual(row["target_ns"], row["initial"][2] + 950 * MS)
        self.assertIn("noticed_ns", row)
        a.peer.sendall.assert_called_once_with(b"G")
        a.get.assert_called_with(GET[1:])
        b.peer.sendall.assert_called_once_with(GET)

    def test_ordinary_lost_return_is_retained(self):
        row, _, _ = self.simulate(marked=False, lost=True)
        self.assertEqual(row["prefix_target_ns"], row["initial"][1] + 940 * MS)
        self.assertEqual(row["marks"], [])
        self.assertTrue(row["waiter_ok"])
        self.assertEqual(row["reuse_error"], "ConnectionResetError")
        self.assertFalse(row["passed"])

    def test_quiet_and_deadline(self):
        for elapsed, expected in ((.999, True), (1., False)):
            row, a, b = self.simulate(swap=False, elapsed=elapsed)
            self.assertEqual(row["passed"], expected)
            self.assertIn("eof_ns", row)
            self.assertNotIn("target_ns", row)
            a.reader.read.assert_called_once_with(1)
            a.peer.sendall.assert_not_called()
            b.peer.sendall.assert_not_called()
            b.get.assert_called_with(GET)
