"""Link the fixed-buffer proof to the actual disposable compiler inputs."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import armed_pressure, build, one_buffer
from ..check_window import boundary


def emitted(variant):
    class Captured(Exception):
        pass

    def run(args, **kwargs):
        if args[0] == "blood":
            root = kwargs["cwd"].parents[1] / "src/blood"
            raise Captured((root / "idle.blood").read_text(), (root / "application.blood").read_text())
        if args[0] != "tar":
            raise AssertionError("unexpected build step")
        return subprocess.run(args, **kwargs)

    with patch.object(build, "subprocess", wraps=subprocess) as proc:
        proc.run.side_effect = run
        try:
            variant.compile_host(Path("unused"))
        except Captured as e:
            return e.args
    raise AssertionError("missing example")


class OneBuffer(unittest.TestCase):
    def test_ordered(self):
        subprocess.run(["lean", "-DwarningAsError=true", Path(__file__).with_name("OneBuffer.lean")],
                       check=True)

    def check_scope(self, base, idle, app):
        old_idle, old_app = base
        loop = boundary.function(idle, "deliver_buffer")
        self.assertEqual(idle, old_idle + "\n" + loop + "\n")
        old = boundary.function(old_idle, "deliver")
        self.assertIn("if sent < first.len { try std.sys.Net.send_vectored2(peer, first[sent..first.len], body) }", old)
        self.assertIn("while sent < total {\n        require_time(until)?\n        let result =", loop)
        self.assertIn("let total = buffer.len()", loop)
        self.assertIn("let result = try std.sys.Net.send_from(peer, buffer, sent)\n        match result {", loop)
        self.assertEqual(loop.count("sent +="), 1)
        self.assertIn('if n == 0 { fail std.sys.io_of(std.os.EIO, "") }\n                sent += n', loop)
        self.assertEqual(loop[loop.index("        match result {"):], old[old.index("        match result {"):])
        self.assertIn("rest.sent = sent", boundary.function(idle, "wait_to_send"))

        # Invert only the three eligible calls. Even the ordinary parked
        # response can have a body and tail on resume and stays vectored.
        self.assertEqual(app.count("deliver_buffer("), 3)
        for name, expected in (("tx", 2), ("rest.first", 1)):
            call = f"deliver_buffer(peer, {name}, mut sent,"
            self.assertEqual(app.count(call), expected)
            app = app.replace(call, f'deliver(peer, {name}.view_of(), b"", b"", mut sent,')
        self.assertEqual(app, old_app)

    def test_emitted(self):
        base = emitted(armed_pressure)
        idle, app = emitted(one_buffer)
        self.check_scope(base, idle, app)
        loop = boundary.function(idle, "deliver_buffer")
        for before, after in (("buffer, sent)", "buffer, 0)"),
                              ("sent += n", "sent += 1"),
                              ("if !looked {", "sent += 1\n                if !looked {"),
                              ("while sent < total", "while sent <= total")):
            with self.subTest(before=before), self.assertRaises(AssertionError):
                self.check_scope(base, idle.replace(loop, loop.replace(before, after)), app)
        bad = app.replace("deliver(peer, rest.first.view_of(), content, rest.tail.view_of(),",
                          "deliver_buffer(peer, rest.first,")
        with self.assertRaises(AssertionError):
            self.check_scope(base, idle, bad)
