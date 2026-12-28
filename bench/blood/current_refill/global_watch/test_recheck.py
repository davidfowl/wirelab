"""Send after a full snapshot and before the decision to close."""
import unittest

from . import natural_vacancy as nv, test_natural_vacancy as fixture, test_storage
from ..switch_build import change

SEND = """
        let n = std.sys.Net.send_vectored2(client, b"G", b"") ?? 0
        table.delivered = n == 1 && (sample(guest.peer) ?? false)"""


def late(src):
    code = fixture.program(src)
    code = change(code, "    departures: u64 = 0,", "    departures: u64 = 0,\n    delivered: bool = false,")
    code = change(code, "fn give_up(listener: Acceptor,", "fn give_up(client: std.os.Fd, listener: Acceptor,")
    code = change(code, "give_up(Acceptor {},", "give_up(client, Acceptor {},")
    code = change(code, nv.SCAN, nv.SCAN + SEND)
    code = change(code, "        dispatched = ready_now(guest.peer)", """
        let buf = std.bytes.Bytes.new()
        let n = std.sys.Net.recv_upto(guest.peer, mut buf, 1) ?? 0
        dispatched = n == 1 && buf.view_of()[0] == b"G"[0]""")
    code = change(code, "    release(move table)", "    let delivered = table.delivered\n    release(move table)")
    code = change(code, "priv fn exercise(", "priv fn received(ok: bool) { assert ok }\npriv fn exercise(")
    code = change(code, "    check_case(mode, returning,", "    received(delivered)\n    check_case(mode, true,")
    return change(code, """for mode in 0..3 {
            exercise(mode, false)?
            exercise(mode, true)?
        }""", "exercise(0, false)?")


class Recheck(unittest.TestCase):
    def test_late(self):
        src = fixture.source()
        second = nv.recheck(src)
        for program in (fixture.program(second), late(second)):
            status, log = test_storage.native(program)
            self.assertEqual(status, 0, log)
        # Both the first experiment and a second poll before scanning
        # miss the same real byte. Check delivery before grading dispatch.
        early = change(second, nv.SCAN + nv.RECHECK, nv.RECHECK + nv.SCAN)
        wrong = change(late(second), SEND, SEND.replace('b"G"', 'b"Z"'))
        for program in (late(nv.protect(src)), late(early), wrong):
            status, log = test_storage.native(program)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_case", log)

    def test_interleavings(self):
        from . import model

        model.check("safe", module="AfterScan")
        model.check("omit", 'result = "retire"', "observed = TRUE", module="AfterScan")
        model.check("saved", 'result = "dispatch"', "scannedFull = TRUE", module="AfterScan")
        model.check("later", 'phase = "close"', "pending = TRUE", "observed = FALSE", module="AfterScan")
