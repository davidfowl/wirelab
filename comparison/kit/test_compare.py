"""Check that the comparison itself notices what it should. No server needed."""
import json
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare as kit  # noqa: E402

CASES = {c["id"]: c for c in json.loads(kit.run.CASES.read_text())["cases"]}
LINE = CASES["server.request-line"]
REFUSED = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
PAGE = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 4\r\nConnection: close\r\n\r\noops"
SERVED = (b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\nHello World!"
          b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\nConnection: close\r\n\r\n")


def against(image, close=True, case=LINE, pick="invalid line 1, split at byte 0"):
    """Judge one schedule against a peer that always answers with these bytes."""
    label, writes, end_input, expected = next(x for x in kit.run.server_exchanges(case) if x[0] == pick)
    done = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def serve():
            peer, _ = listener.accept()
            with peer:
                size = sum(map(len, writes))
                while size > 0:
                    size -= len(peer.recv(65536))
                peer.sendall(image)
                if not close:
                    done.wait(10)
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            return kit.judge(case, writes, end_input, expected, listener.getsockname())
        finally:
            done.set()
            thread.join()


class JudgeTests(unittest.TestCase):
    def test_exact_reply(self):
        self.assertEqual(against(REFUSED), {"verdict": "same"})
        self.assertEqual(against(SERVED, pick="valid line 0, split at byte 0"), {"verdict": "same"})

    def test_error_page_is_a_detail(self):
        self.assertEqual(against(PAGE)["verdict"], "details")

    def test_acceptance_is_a_decision(self):
        row = against(SERVED)
        self.assertEqual((row["verdict"], row["observed"]), ("decision", "200, 200, closed"))

    def test_open_connection_is_a_decision(self):
        self.assertEqual(against(REFUSED, close=False)["observed"], "400, open")

    def test_second_reply_after_refusal_is_a_decision(self):
        self.assertEqual(against(PAGE + SERVED)["verdict"], "decision")

    def test_changed_content_is_a_decision(self):
        row = against(SERVED.replace(b"World", b"Wurld"), pick="valid line 0, split at byte 0")
        self.assertEqual(row["verdict"], "decision")

    def test_reply_inside_a_short_body(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\na"
        case = CASES["stream.short"]
        self.assertEqual(against(head, case=case, pick="split at body byte 0"), {"verdict": "same"})
        row = against(head + b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n", case=case, pick="split at body byte 0")
        self.assertEqual(row["verdict"], "decision")


class ExplanationTests(unittest.TestCase):
    entry = dict(id="page", servers=["X"], kind="allowed", profile="server", verdict="details",
                 schedule="a.*", observed="length", why="because")
    row = dict(profile="server", schedule="abc", verdict="details", observed="400", detail="length differs")

    def test_explanation_cannot_cross_profiles(self):
        row = dict(self.row, profile="storage")
        self.assertEqual(len(kit.explain("X", [row], [self.entry])), 1)
        self.assertNotIn("difference", row)

    def test_each_difference_needs_exactly_one_entry(self):
        self.assertEqual(kit.explain("X", [dict(self.row)], [self.entry]), [])
        self.assertEqual(len(kit.explain("X", [dict(self.row)], [])), 1)
        self.assertEqual(len(kit.explain("X", [dict(self.row)], [self.entry, dict(self.entry, id="again")])), 1 + 2)

    def test_an_entry_for_details_cannot_excuse_a_decision(self):
        self.assertTrue(kit.explain("X", [dict(self.row, verdict="decision", observed="length")], [self.entry]))

    def test_unused_entry_is_reported(self):
        same = dict(profile="server", schedule="abc", verdict="same")
        self.assertEqual(len(kit.explain("X", [same], [self.entry])), 1)

    def test_changed_detail_cannot_use_a_specific_explanation(self):
        entry = dict(self.entry, detail="length missing")
        self.assertTrue(kit.explain("X", [dict(self.row)], [entry]))

    def test_duplicate_cannot_replace_a_missing_pressure_schedule(self):
        row = dict(profile="pressure", schedule="pressure.progress: resume")
        server = {"profiles": {"pressure": []}}
        self.assertEqual(len(kit.coverage("X", server, [row, row])), 2)

    def test_unlocated_reset_does_not_count_as_a_missing_status(self):
        entries = kit.load_entries(kit.HERE / "differences.json")
        entry = next(e for e in entries if e["id"] == "silent-eof-request-body")
        row = dict(profile="requestBody", schedule="requestBody: drain fixed EOF after 1",
                   verdict="decision", observed="[Errno 104] Connection reset by peer")
        self.assertTrue(kit.explain("Kestrel", [row], [entry]))
        reader = Mock()
        reader.readline.side_effect = ConnectionResetError()
        with self.assertRaisesRegex(ValueError, "while reading expected status 400") as observed:
            kit.request_body.response(reader, 400, True)
        row["observed"] = str(observed.exception)
        self.assertEqual(kit.explain("Kestrel", [row], [entry]), [])

    def test_follow_up_never_replaces_the_strict_verdict(self):
        case = CASES["shutdown.held.finish"]
        strict = dict(passed=False, error="partial head reset", waitingPeerError=True)
        peers = dict(idle="eof", partialHead="eof", active="complete")
        with patch.object(kit.shutdown, "observe_cases", side_effect=[[strict], [dict(passed=True, peers=peers)]]) as run:
            [row] = kit.shutdown_results([case], ["host"])
        self.assertEqual([c.kwargs for c in run.call_args_list], [{}, {"collect_peers": True}])
        self.assertEqual((row["verdict"], row["observed"]), ("decision", strict["error"]))
        self.assertEqual(row["followUp"], dict(peers=peers))

    def test_probe_keeps_the_strict_error_and_the_active_failure(self):
        case = CASES["shutdown.held.finish"]
        host = ("import sys; sys.path.insert(0, sys.argv[1]); from test_runner import partial_head_host; "
                "partial_head_host(b'don', False, int(sys.argv[2]))")
        command = [sys.executable, "-u", "-c", host, str(kit.run.CASES.parent)]
        [row] = kit.shutdown_results([case], command)
        self.assertEqual(row["observed"], "Connection reset while waiting for partial head EOF")
        self.assertEqual(row["followUp"]["peers"], dict(idle="eof", partialHead="reset", active="failed"))
        self.assertIn("received 3 of 4 bytes", row["followUp"]["activeError"])

    def test_active_failure_alone_does_not_trigger_a_retry(self):
        case = CASES["shutdown.held.finish"]
        with patch.object(kit.shutdown, "observe_cases", return_value=[dict(passed=False, error="short")]) as run:
            [row] = kit.shutdown_results([case], ["host"])
        run.assert_called_once()
        self.assertNotIn("followUp", row)

    def test_known_reset_cannot_cover_a_changed_or_missing_active_result(self):
        follow = dict(peers=dict(idle="eof", partialHead="reset", active="complete"))
        row = dict(profile="shutdown", schedule="shutdown.held.finish", verdict="decision", observed="reset")
        entry = dict(id="held", servers=["X"], profile="shutdown", schedule="shutdown[.]held[.]finish",
                     observed="^reset$", verdict="decision", followUp=follow)
        self.assertEqual(kit.explain("X", [dict(row, followUp=follow)], [entry]), [])
        for changed in (None, dict(follow, controlError="restart"), dict(setupError="no host"),
                        dict(peers=dict(follow["peers"], active="failed"), activeError="short reply")):
            with self.subTest(changed=changed):
                self.assertTrue(kit.explain("X", [dict(row, followUp=changed)], [entry]))

    def test_recorded_schedules_and_explanations(self):
        manifest = json.loads((kit.HERE / "servers.json").read_text())
        entries = kit.load_entries(kit.HERE / "differences.json")
        for name, server in manifest.items():
            with self.subTest(server=name):
                saved = json.loads((kit.HERE / "results" / f"{name.lower()}.json").read_text())
                self.assertEqual(saved["server"], name)
                rows = saved["rows"]
                self.assertEqual(kit.coverage(name, server, rows), [])
                ids = [row.pop("difference", None) for row in rows]
                self.assertEqual(kit.explain(name, rows, entries), [])
                self.assertEqual(ids, [row.get("difference") for row in rows])


if __name__ == "__main__":
    unittest.main()
