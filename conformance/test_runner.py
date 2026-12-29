"""Exercise the observer with complete, truncated and deliberately altered replies."""
from contextlib import redirect_stdout
import io
import json
import socket
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from types import SimpleNamespace
from unittest.mock import patch

from test_continue_pipeline import ContinuePipelineTests
import check
import framing
import handoff
import close_policy
import pipeline_handoff
import pipeline_write
import pipeline_pressure
import switch_failure
import echo_relay
import tunnel
import forward
import server_handoff
import shutdown
import suite
import upgrade_fields
import window
import download
import source

from run import CASES, admission_step, equal, finish_pipeline, observe_client_close, observe_request, quiet, reply, upload_bytes, wire


class KitTests(unittest.TestCase):
    def test_export_covers_model_driver(self):
        # Record the real schedule, including models reached through helpers.
        with patch.object(check, "check_model") as run:
            check.run_models(None, None)
        models = {call.args[2] for call in run.call_args_list}
        self.assertIn("Forward", models)
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "kit.zip"
            with redirect_stdout(io.StringIO()):
                check.export(archive)
            with ZipFile(archive) as bundle:
                for name in sorted(models):
                    for extension in ("tla", "cfg"):
                        path = f"tla/{name}.{extension}"
                        with self.subTest(path=path):
                            self.assertIn(path, bundle.namelist())
                            self.assertEqual(bundle.read(path), (check.ROOT / path).read_bytes())


class ForwardTests(unittest.TestCase):
    def test_destinations(self):
        cases = list(forward.cases())
        self.assertEqual(len(set(cases)), 33)
        accepted = [c for c in cases if c.target]
        self.assertEqual(len(accepted), 9)
        self.assertEqual(sum(len(f"{c.method} {c.target} HTTP/1.1") == 8192 for c in accepted), 2)
        self.assertEqual({c.target for c in accepted if c.method == "OPTIONS" and c.authority == "origin.test"},
                         {"http://origin.test", "http://origin.test/"})

    def test_wrong_host_and_partial_batch(self):
        valid, invalid = list(forward.cases())[0], list(forward.cases())[-1]
        wrong_host = forward.batch(valid).replace(b"Host: Origin.test:080", b"Host: proxy.test:8080")
        for case, sent in [(valid, wrong_host), (invalid, forward.FIRST)]:
            client, peer = socket.socketpair()
            with client, peer:
                client.sendall(sent)
                client.shutdown(socket.SHUT_WR)
                with self.assertRaisesRegex(ValueError, "request differs"):
                    forward.dialog(peer, case)


class TunnelTests(unittest.TestCase):
    def test_compatibility_is_scoped(self):
        rows = {c[0]: c for c in close_policy.schedules()}
        self.assertEqual(len(rows), 4080)
        self.assertEqual(rows["close.compat-connect.299 width=1"][4], "299")
        self.assertEqual(rows["close.compat-upgrade.inside width=1"][4], "101")
        for case in ("compat-upgrade.101", "compat-connect.103", "compat-connect.invalid", "connect.299"):
            with self.assertRaisesRegex(ValueError, "expected failed"):
                handoff.observe(rows[f"close.{case} width=1"], "101 1 - 00")


    def test_destination_is_independent_of_proxy(self):
        self.assertEqual(tunnel.request("origin.test:443"),
                         b"CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n")
        self.assertEqual(tunnel.batch(1234).count(b"Host: localhost:1234\r\n"), 2)
        cases = list(tunnel.cases())
        self.assertEqual(len(set(cases)), 50)
        self.assertEqual({c.status for c in cases if c.granted and c.closing}, {200, 201, 204, 299})
        self.assertFalse(any(c.granted and c.closing_hint for c in cases))
        self.assertFalse(any(c.granted and c.closing and not c.compat for c in cases))


class EchoRelayTests(unittest.TestCase):
    def test_exact_bytes_after_switch(self):
        data = echo_relay.DATA
        echo_relay.verify(data, data)
        for wrong in (*echo_relay.TRACES.values(), data + b"x"):
            with self.assertRaisesRegex(ValueError, "echo differs"):
                echo_relay.verify(data, wrong)


class UpgradeFieldTests(unittest.TestCase):
    def test_both_roles_receive_the_same_values(self):
        rows = list(upgrade_fields.cases())
        self.assertEqual(len(rows), 334)
        self.assertEqual(len({r.name for r in rows}), len(rows))
        clients = list(handoff.field_cases())
        servers = list(server_handoff.field_cases())
        self.assertEqual(len(clients), 1964)
        self.assertEqual(len(servers), len(clients))
        self.assertEqual(len({r[0] for r in clients}), len(clients))
        self.assertEqual(len({r.name for r in servers}), len(servers))
        i = 0
        for row in rows:
            for position in range(len(row.values) + 1):
                label = row.name if not position else f"{row.name}.at{position}"
                for narrow in (True, False):
                    name, _, width, data, status, count, _ = clients[i]
                    server = servers[i]
                    i += 1
                    def verify_head(head, nomination):
                        lines = head.split(b"\r\n")
                        self.assertEqual(lines.pop(position), nomination.rstrip(b"\r\n"))
                        self.assertEqual(lines, [b"Upgrade:" + v for v in row.values])
                    prefix = server_handoff.GET + server_handoff.HOST
                    self.assertTrue(data.startswith(handoff.SWITCH))
                    self.assertTrue(server.data.startswith(prefix))
                    response, tail = data[len(handoff.SWITCH):].split(b"\r\n\r\n", 1)
                    request, payload = server.data[len(prefix):].split(b"\r\n\r\n", 1)
                    verify_head(response, handoff.OPTION)
                    verify_head(request, server_handoff.NOMINATE)
                    self.assertEqual(tail, handoff.OPAQUE)
                    self.assertEqual(payload, server_handoff.PAYLOAD if row.server == 101 else b"")
                    self.assertEqual((width, server.width), (1, 1) if narrow else (len(data), len(server.data)))
                    self.assertEqual((name, server.name), (f"fields.{label} width={width}",
                                                            f"fields.{label} width={server.width}"))
                    self.assertEqual((status, server.status), (row.client, row.server))
                    self.assertEqual(count is not None, status == "101")
                    self.assertEqual(server.transfer >= 0, server.status == 101)
        self.assertEqual(i, len(clients))

    def test_charge_and_role_boundaries(self):
        rows = {r.name: r for r in upgrade_fields.cases()}
        for count in (15, 16, 17):
            one, two = (rows[f"empty.{count}.{kind}"] for kind in ("single", "split"))
            self.assertEqual(b",".join(two.values), one.values[0])
            self.assertEqual(one.values[0], b"," * count + b"chat/Ab")
            for row in (one, two):
                self.assertEqual((row.server, row.client), (400, "failed") if count == 17 else (101, "101"))
        for name, expected in (("list.mm.1", (101, "failed")), ("list.em.1", (101, "101")),
                               ("list.xm.0", (101, "failed")), ("list.x.0", (403, "failed")),
                               ("no-version", (400, "failed"))):
            self.assertEqual((rows[name].server, rows[name].client), expected)


class HandoffTests(unittest.TestCase):
    def test_empty_stream_and_rejection_have_different_owners(self):
        tunnel = next(c for c in handoff.schedules() if c[0] == "tunnel empty")
        sent = b"CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n"
        handoff.observe(tunnel, f"200 {len(tunnel[3])} - {(sent + handoff.WRITE).hex()}")
        with self.assertRaisesRegex(ValueError, "expected 200"):
            handoff.observe(tunnel, f"failed {len(tunnel[3])} - {sent.hex()}")
        refused = next(c for c in handoff.schedules() if c[0] == "refused width=1")
        with self.assertRaisesRegex(ValueError, "unexpected bytes"):
            handoff.observe(refused, f"failed 25 - {(sent + handoff.WRITE).hex()}")

    def test_status_classes_and_interim_completion(self):
        rows = {case[0]: case for case in handoff.status_cases()}
        self.assertEqual(len(rows), 1000)
        for code, tunnel, upgrade in [
            (100, "200", "101"), (101, "failed", "101"), (199, "200", "101"),
            (200, "200", "failed"), (299, "299", "failed"), (300, "failed", "failed"),
            (599, "failed", "failed"),
        ]:
            self.assertEqual(rows[f"status.connect.{code}"][4], tunnel)
            self.assertEqual(rows[f"status.upgrade.{code}"][4], upgrade)
        with self.assertRaisesRegex(ValueError, "expected 299"):
            handoff.observe(rows["status.connect.299"], "failed 0 - -")

    def test_server_transfer_requires_flush_and_exact_suffix(self):
        case = next(server_handoff.schedules())
        head = b"HTTP/1.1 200 OK\r\nX-Accept: yes\r\n\r\n"
        data = (head + server_handoff.GREETING).hex()
        line = f"1 1 {case.transfer} {len(head)} {case.payload.hex()} {data}"
        server_handoff.observe(case, line)
        for altered, message in [
            (line.replace(f" {len(head)} ", " 0 "), "before the exact head"),
            (line.replace(case.payload.hex(), case.payload[1:].hex()), "opaque input"),
            ("2" + line[1:], "HTTP handler count"),
            (line + "00", "post-head output"),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                server_handoff.observe(case, altered)

    def test_server_decisions_distinguish_framing_from_decoded_size(self):
        rows = {c.name: c for c in server_handoff.decisions()}
        self.assertEqual(len(rows), 288)
        self.assertEqual(sum(c.interim for c in rows.values()), 64)
        self.assertEqual(sum(c.transfer >= 0 for c in rows.values()), 6)
        self.assertEqual(rows["gate.GET.0.0.empty.1.1.1"].status, 101)
        zero = rows["gate.GET.0.0.chunks.1.1.1"]
        self.assertTrue(zero.data.endswith(b"0\r\n\r\n"))
        self.assertEqual((zero.calls, zero.status, zero.transfer), (1, 403, -1))
        denied = rows["gate.CONNECT.0.1.fixed.1.0.0"]
        self.assertEqual((denied.calls, denied.status, denied.interim), (0, 400, False))
        ordinary = rows["gate.GET.0.1.fixed.1.1.1"]
        reject = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"
        hint = b"HTTP/1.1 100 Continue\r\n\r\n"
        server_handoff.observe(ordinary, f"1 0 -1 0 - {(hint + reject).hex()}")
        with self.assertRaisesRegex(ValueError, "missing 100 Continue"):
            server_handoff.observe(ordinary, f"1 0 -1 0 - {reject.hex()}")
        with self.assertRaisesRegex(ValueError, "wrong response status"):
            server_handoff.observe(ordinary, f"1 0 -1 0 - {(hint + hint + reject).hex()}")

    def test_server_flush_failure_never_grants_ownership(self):
        case = next(c for c in server_handoff.schedules() if c.name == "connect flush-error")
        head = b"HTTP/1.1 200 OK\r\nX-Accept: yes\r\n\r\n"
        server_handoff.observe(case, f"1 0 -1 0 - {head.hex()}")
        with self.assertRaisesRegex(ValueError, "owner count"):
            server_handoff.observe(case, f"1 1 0 0 - {head.hex()}")

    def test_read_ahead_stays_with_the_new_owner(self):
        case = next(c for c in handoff.schedules() if c[0] == "tunnel width=2")
        self.assertEqual(case[5], 20)
        sent = b"CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n" + handoff.WRITE
        handoff.observe(case, f"200 20 {handoff.OPAQUE.hex()} {sent.hex()}")
        with self.assertRaisesRegex(ValueError, "read count"):
            handoff.observe(case, f"200 19 {handoff.OPAQUE.hex()} {sent.hex()}")
        for payload in (handoff.OPAQUE[1:], handoff.OPAQUE + handoff.OPAQUE):
            with self.assertRaisesRegex(ValueError, "opaque bytes"):
                handoff.observe(case, f"200 20 {payload.hex()} {sent.hex()}")


def partial_head_host(body, reset_after_release, port):
    """Loopback control for #116. Vary the active body and the partial peer's reset order."""
    address = ("127.0.0.1", port)

    def command(expected):
        line = sys.stdin.readline()
        if not line:  # The strict observer stops at the first mismatch.
            raise SystemExit
        equal(line.rstrip(), expected, "control")

    def accept(request, answer=b""):
        peer, _ = listener.accept()
        with peer.makefile("rb") as reader:
            equal(reader.read(len(request)), request, "control request")
        if answer:
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(answer) + answer)
        return peer

    with socket.create_server(address) as listener:
        print("ready")
        probe = shutdown.fetch(b"/probe")
        idle = accept(probe, b"ok")
        partial = accept(probe + b"GET /next HTTP/1.1\r\nHost:", b"ok")
        active = accept(shutdown.fetch(b"/held") + shutdown.NEXT)
        print("entered")
        command("stop")

    def close_waiting_peers():
        idle.close()
        partial.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        partial.close()

    if not reset_after_release:
        close_waiting_peers()
    print("draining")
    command("release")
    if reset_after_release:
        close_waiting_peers()
    active.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\n" + body)
    active.close()
    print("stopped Drained 0")
    command("restart")
    with socket.create_server(address) as listener:
        print("ready")
        with accept(probe, b"new"):
            command("stop")
    print("stopped Drained 0")


class ObserverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case["id"]: case for case in json.loads(CASES.read_text())["cases"]}

    def test_controlled_reads(self):
        rows = {label: expected for label, _, expected in window.schedules()}
        self.assertEqual(rows["eof.fixed extra=1 width=2"], "200 6100ff62 42 ready")
        self.assertEqual(rows["eof.fixed extra=1 width=4"], "200 6100ff62 43 refused")
        self.assertEqual(rows["eof.fixed extra=0 width=4"], "200 6100ff62 42 ready")
        self.assertFalse(any(label.startswith("eof.until-close") for label in rows))

    def test_read_endings(self):
        rows = {label: expected for label, _, expected in window.endings()}
        self.assertEqual(rows["eof.until-close cut=19 end=error width=1"], "failed - 19 refused error")
        self.assertEqual(rows["eof.until-close cut=19 end=fin width=1"], "200 - 19 refused fin")
        self.assertEqual(rows["eof.until-close cut=23 end=fin width=23"], "200 6100ff62 23 refused fin")
        self.assertEqual(rows["eof.until-close cut=23 end=error width=23"], "failed - 23 refused error")
        self.assertEqual(rows["eof.fixed cut=42 end=error width=1"], "200 6100ff62 42 ready unread")
        self.assertEqual(rows["eof.hints-trailer cut=123 end=fin width=1"], "failed - 123 refused fin")

    def test_swallowed_error(self):
        answers = [expected for _, _, expected in window.endings()]
        with patch("window.subprocess.run") as execute:
            execute.return_value.stdout = "\n".join(answers).replace("failed - 19 refused error",
                                                                     "200 - 19 refused error").encode()
            with self.assertRaisesRegex(ValueError, "cut=19 end=error"):
                window.check(["probe"], terminal=True)

    def test_window_observer(self):
        answers = [expected for _, _, expected in window.schedules()]
        with patch("window.subprocess.run") as execute:
            execute.return_value.stdout = b""
            with self.assertRaisesRegex(ValueError, "observations"):
                window.check(["probe"])
            execute.return_value.stdout = "\n".join(answers).replace("refused", "ready", 1).encode()
            with self.assertRaisesRegex(ValueError, "eof.fixed extra=1"):
                window.check(["probe"])

    def test_eof_framed(self):
        for case in self.cases.values():
            if not case["id"].startswith("eof.") or case["boundary"] == "eof":
                continue
            end = len(case["head"] + case["encoded"])
            for cut in range(end):
                self.assertEqual(suite.run.eof_observation(case, cut),
                                 (True, False, b"failed closed\nrefused closed\n"))
            fin, reuse, output = suite.run.eof_observation(case, end)
            self.assertFalse(fin)
            self.assertEqual(reuse, case["boundary"] == "persistent")
            self.assertTrue(output.endswith(b"204 0 closed\n" if reuse else b"refused closed\n"))

    def test_eof_body_and_state(self):
        case = self.cases["eof.fixed"]
        self.assertEqual(suite.run.eof_observation(case, 42),
                         (False, True, b"200 4 ready\na\x00\xffb204 0 closed\n"))
        case = self.cases["eof.until-close"]
        for cut in range(19, 24):
            data = b"a\x00\xffb"[:cut-19]
            self.assertEqual(suite.run.eof_observation(case, cut),
                             (True, False, b"200 %d closed\n" % len(data) + data + b"refused closed\n"))
        self.assertEqual(suite.run.eof_observation(case, 18),
                         (True, False, b"failed closed\nrefused closed\n"))

    def test_invalid_eof_vector(self):
        case = self.cases["eof.until-close"]
        for bad in (dict(case, boundary="auto"), dict(case, decoded="x"), dict(case, head="")):
            with self.assertRaises(ValueError):
                suite.run.eof_observation(bad, 0)
        for cut in (-1, 24):
            with self.assertRaises(ValueError):
                suite.run.eof_observation(case, cut)

    def test_shutdown_control(self):
        cases = [c for c in self.cases.values() if c["id"].startswith("shutdown.")]
        self.assertEqual(len(cases), 24)
        with patch("shutdown.schedule", return_value={"stop_ms": 1, "restart": True}) as schedule:
            events = list(suite.run.observe("shutdown", cases, ["host"], 0))
            self.assertTrue(all(e["passed"] for e in events))
            self.assertEqual(schedule.call_count, 24)
            schedule.reset_mock()
            wrong = dict(cases[0], expire=True)
            [failure] = suite.run.observe("shutdown", [wrong], ["host"], 0)
            self.assertFalse(failure["passed"])
            schedule.assert_not_called()

    def test_shutdown_partial_head_reset_keeps_active_outcome(self):
        case = self.cases["shutdown.held.finish"]
        host = ("import sys; sys.path.insert(0, sys.argv[1]); from test_runner import partial_head_host; "
                "partial_head_host(sys.argv[2].encode(), sys.argv[3] == 'after', int(sys.argv[4]))")
        command = [sys.executable, "-u", "-c", host, str(CASES.parent)]
        error = "Connection reset while waiting for partial head EOF"
        [strict] = shutdown.observe_cases([case], command + ["done", "before"], 0)
        self.assertFalse(strict["passed"])
        self.assertEqual(strict["error"], error)
        self.assertTrue(strict["waitingPeerError"])
        for body, reset, outcome in (("done", "before", "complete"), ("don", "before", "failed"),
                                     ("done", "after", "complete")):
            with self.subTest(body=body, reset=reset):
                [result] = shutdown.observe_cases([case], command + [body, reset], 0, collect_peers=True)
                self.assertFalse(result["passed"])
                self.assertEqual(result["error"], error)
                self.assertEqual(result["peers"], {"idle": "eof", "partialHead": "reset", "active": outcome})
                if outcome == "failed":
                    self.assertIn("received 3 of 4 bytes", result["activeError"])
                else:
                    self.assertNotIn("activeError", result)

    def test_waiting_peers_share_one_deadline(self):
        idle, partial = io.BytesIO(b""), io.BytesIO(b"")
        observations = shutdown.PeerOutcomes()
        observations.peers = dict(idle="open", partialHead="open", active="unobserved")
        with patch("shutdown.time.monotonic", side_effect=[10, 10.75, 10.75]), patch(
                "shutdown.select.select", side_effect=[([partial], [], []), ([], [], [])]) as ready:
            observations.waiting([idle, partial], 11)
        self.assertIn("still open", observations.first_error)
        self.assertEqual([call.args[-1] for call in ready.call_args_list], [1, .25])
        self.assertEqual(observations.peers, dict(idle="open", partialHead="eof", active="unobserved"))

    def test_late_waiter_eof_is_inconclusive(self):
        idle, partial = io.BytesIO(b""), io.BytesIO(b"")
        observations = shutdown.PeerOutcomes()
        observations.peers = dict(idle="open", partialHead="open", active="complete")
        with patch("shutdown.time.monotonic", side_effect=[10, 11.01]), patch(
                "shutdown.select.select", return_value=([idle, partial], [], [])):
            observations.waiting([idle, partial], 11)
        self.assertIn("inconclusive", observations.first_error)
        self.assertEqual(observations.peers, dict(idle="unobserved", partialHead="unobserved", active="complete"))

    def test_staggered_readers(self):
        for phase, kinds in shutdown.STAGGERED.items():
            self.assertEqual(len(kinds), 3)
            self.assertNotEqual(kinds[0], kinds[1])
            for ending, expire in (("finish", False), ("expire", True)):
                case = self.cases[f"shutdown.{phase}.{ending}"]
                self.assertEqual((case["phase"], case["expire"]), (phase, expire))
                for wrong in (dict(case, deadline=True), dict(case, expire=not expire)):
                    with patch("shutdown.schedule") as runner:
                        [failure] = shutdown.observe_cases([wrong], ["host"], 0)
                        self.assertFalse(failure["passed"])
                        runner.assert_not_called()

    def test_reader_windows_must_be_distinct(self):
        self.assertAlmostEqual(shutdown.check_reader_windows(1.2, .01, (2.4, 2.42, 3.6)), 3.0)
        for bounds in ((2.4, 2.7, 3.6), (2.4, 2.42, 3.2), (1.2, 2.4, 3.6)):
            with self.assertRaisesRegex(TimeoutError, "inconclusive"):
                shutdown.check_reader_windows(1.2, .01, bounds)

    def test_survivors_cannot_disappear_silently(self):
        for position in (0, 1):
            left, right = socket.socketpair()
            other, peer = socket.socketpair()
            with left, right, other, peer, patch("shutdown.time.monotonic", return_value=2):
                host = SimpleNamespace(stdout=peer)
                right.close()
                sockets = [left, other] if position == 0 else [other, left]
                with self.assertRaisesRegex(ValueError, "younger reader failed"):
                    shutdown.check_survivors(host, sockets, 3)
                with self.assertRaisesRegex(TimeoutError, "inconclusive"):
                    shutdown.check_survivors(host, sockets, 2)

    def test_shutdown_body_deadline(self):
        for updates in (dict(expire=True), dict(phase="held", id="shutdown.held.deadline"),
                        dict(deadline=1), dict(deadline=False)):
            case = dict(self.cases["shutdown.read.deadline"], **updates)
            with patch("shutdown.schedule") as schedule:
                [failure] = shutdown.observe_cases([case], ["host"], 0)
                self.assertFalse(failure["passed"])
                schedule.assert_not_called()

    def test_shutdown_stream_stop_cutoff(self):
        # Run the observer with a scripted host. Both stop times display as
        # 2000.000 ms, but only the first is within the scheduling allowance.
        case = self.cases["shutdown.stream.expire"]
        for stopped, passed in ((12, True), (12.0000001, False)):
            ticks = [9, 9.5, 10, 10.0041234, 10.1, 10.9512346, 11.1023456, stopped]
            with (self.subTest(stopped=stopped), patch("shutdown.child") as child,
                  patch("shutdown.socket") as sockets, patch("shutdown.reply"), patch("shutdown.check_grace"),
                  patch("shutdown.time.monotonic", side_effect=ticks),
                  patch("shutdown.control_line", side_effect=lambda proc, expected: expected.encode("ascii"))):
                host = child.return_value.__enter__.return_value
                host.wait.return_value = 0
                host.stdout.read.return_value = b""
                sockets.create_connection.side_effect = ConnectionRefusedError
                sock = sockets.socket.return_value.__enter__.return_value
                sock.makefile.side_effect = lambda *a, **kw: io.BytesIO()
                [result] = shutdown.observe_cases([case], ["host"], 0)
            self.assertEqual(result["passed"], passed, result)
            self.assertEqual(result["streamStop"], dict(draining_ms=4.123, before_eof_ms=951.235,
                                                        eof_ms=1102.346, stopped_ms=2000))
            if passed:
                self.assertTrue(result["restart"])
            else:
                self.assertEqual(result["error"], "shutdown exceeded grace and scheduling allowance of 2000 ms "
                                 "(draining after 4.1 ms, stopped after 2000.0 ms)")

    def test_shutdown_read_report_cutoff(self):
        # These both display as 1350.000 ms. Compare before rounding.
        shutdown.check_read_report(0, .004, .951, 1.3499999, 1000)
        with self.assertRaisesRegex(shutdown.LateReadReport, "required below 1350 ms"):
            shutdown.check_read_report(0, .004, .951, 1.35, 1000)

    def test_shutdown_read_report_failure(self):
        for phase in ("read", "trailers"):
            case = self.cases[f"shutdown.{phase}.expire"]

            def late(*args, outcomes):
                if outcomes:
                    outcomes.peers = dict(active="observing")
                    outcomes.first_error = "idle EOF"
                shutdown.check_read_report(10, .004, 10.951, 11.451, 1000)

            for tracking in (False, True):
                with patch("shutdown.schedule", side_effect=late) as schedule:
                    [failure] = shutdown.observe_cases([case, case], ["host"], 0, collect_peers=tracking)
                    schedule.assert_called_once()
                self.assertFalse(failure["passed"])
                self.assertEqual(failure["id"], case["id"])
                self.assertEqual(failure["grace_ms"], 1000)
                self.assertEqual(failure["draining_ms"], 4)
                self.assertEqual(failure["report_wait_start_ms"], 951)
                self.assertEqual(failure["report_checked_ms"], 1451)
                if tracking:
                    self.assertEqual(failure["error"], "idle EOF")
                    self.assertEqual(failure["peers"]["active"], "failed")
                self.assertIn("1451.000 ms since stop", failure["activeError" if tracking else "error"])

    def test_shutdown_body_observations(self):
        for phase, wrong in (("read", b"complete 1"), ("trailers", b"complete 0")):
            with socket.socket() as peer:
                with patch.object(shutdown, "control_line", return_value=b"complete 0"):
                    with self.assertRaises(ValueError):
                        shutdown.read_result(None, peer, phase, True)
            with socket.socket() as dummy:
                with patch.object(shutdown, "control_line", return_value=wrong), patch.object(socket.socket, "sendall"):
                    with self.assertRaises(ValueError):
                        shutdown.read_result(None, dummy, phase, False)

    def test_shutdown_writer_plan(self):
        self.assertEqual(shutdown.writer_plan("mixed", True, [2, 3]), (1,))
        self.assertEqual(shutdown.writer_plan("writers", True, []), (1, 2, 3))
        self.assertEqual(shutdown.writer_plan("writers", False, [3, 2, 1]), ())
        for order in (None, [1, 1, 2], [True, 2, 3], [2, 3], [1, 2, 4]):
            with self.assertRaises(ValueError):
                shutdown.writer_plan("writers", False, order)

    def test_shutdown_writer_correlation(self):
        with patch.object(shutdown, "LENGTH", 4):
            self.assertEqual(shutdown.body_prefix(io.BytesIO(b"3333"), False, b"3"), 4)
            self.assertEqual(shutdown.body_prefix(io.BytesIO(b"11"), True, b"1"), 2)
            for data in (b"2222", b"1112", b"1111x"):
                with self.assertRaises(ValueError):
                    shutdown.body_prefix(io.BytesIO(data), False, b"1")

    def test_shutdown_writer_short_eof(self):
        with patch.object(shutdown, "LENGTH", 4), patch("shutdown.time.monotonic", side_effect=[10.75, 11.02]):
            with self.assertRaises(shutdown.ShortWrite) as short:
                shutdown.read_writer(io.BytesIO(b"33"), 3, False, 10, 1000, .015)
        self.assertEqual(str(short.exception), "graceful write length expected 4, got 2")
        case = self.cases["shutdown.mixed.expire"]
        with patch("shutdown.schedule", side_effect=short.exception):
            [failure] = shutdown.observe_cases([case], ["host"], 0)
        self.assertFalse(failure["passed"])
        self.assertEqual(failure["error"], "writer 3 delivered 2 of 4 bytes, EOF 1020.0 ms since stop "
                         "(grace 1000 ms, draining at 15.0 ms, resumed at 750.0 ms)")
        self.assertEqual(failure["writer"], 3)
        self.assertEqual(failure["received_bytes"], 2)
        self.assertEqual(failure["eof_ms"], 1020.0)

    def test_shutdown_writer_full_eof(self):
        with patch.object(shutdown, "LENGTH", 4), patch("shutdown.time.monotonic", side_effect=[10.1, 10.25]):
            result = shutdown.read_writer(io.BytesIO(b"2222"), 2, False, 10, 1000, .015)
        self.assertEqual(result, (4, 250.0))

    def test_mixed_mismatch_keeps_later_outcome(self):
        case = self.cases["shutdown.mixed.expire"]
        for second in (b"written 2", b"interrupted 2"):
            lines = [b"interrupted 3", b"interrupted 1", second, b"stopped TimedOut 0"]
            with patch.object(shutdown, "control_line", side_effect=lines) as read, patch(
                    "shutdown.time.monotonic", return_value=11.1):
                with self.assertRaises(shutdown.WriterMismatch) as mismatch:
                    shutdown.mixed_report(None, 2, {2: shutdown.LENGTH}, {2: 1090.0}, 10, 1000)
            self.assertEqual([call.kwargs for call in read.call_args_list],
                             [{}] + [{"deadline": 12}] * 3)
            with patch("shutdown.schedule", side_effect=mismatch.exception):
                [failure] = shutdown.observe_cases([case], ["host"], 0)
            self.assertFalse(failure["passed"])
            self.assertEqual(failure["error"], "host control expected b'written 2', got b'interrupted 3'")
            self.assertEqual(failure["received_bytes"], shutdown.LENGTH)
            self.assertEqual(failure["eof_ms"], 1090.0)
            self.assertEqual(failure["reports"], [[line.decode(), 1100.0] for line in lines])

    def test_mixed_failed_diagnostics_never_mask_first_error(self):
        for extra in (TimeoutError(), ValueError(), b"unknown", b"interrupted 3"):
            with patch.object(shutdown, "control_line", side_effect=[b"interrupted 3", extra]), patch(
                    "shutdown.time.monotonic", return_value=11):
                with self.assertRaisesRegex(shutdown.WriterMismatch, "got b'interrupted 3'") as failed:
                    shutdown.mixed_report(None, 2, {2: 4}, {2: 990.0}, 10, 1000)
            self.assertEqual(failed.exception.observation["reports"], [["interrupted 3", 1000]])
        with patch.object(shutdown, "control_line", return_value=b"interrupted 3") as read, patch(
                "shutdown.time.monotonic", return_value=12):
            with self.assertRaises(shutdown.WriterMismatch):
                shutdown.mixed_report(None, 2, {2: 4}, {2: 990.0}, 10, 1000)
            read.assert_called_once()

    def test_shutdown_writer_events(self):
        with patch.object(shutdown, "control_line", side_effect=[
                b"interrupted 2", b"interrupted 3", b"interrupted 1"]):
            shutdown.interruptions(None, [1, 2, 3])
        for wrong in (b"interrupted 2", b"written 1", b"stopped TimedOut 0"):
            with patch.object(shutdown, "control_line", side_effect=[b"interrupted 2", wrong]):
                with self.assertRaisesRegex(ValueError, "expected one of"):
                    shutdown.interruptions(None, [1, 2])

    def test_shutdown_queue_witness(self):
        with socket.socket() as listener, socket.socket() as client:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            client.connect(listener.getsockname())
            with listener.accept()[0]:
                pair = " ".join(f"0100007F:{sock.getsockname()[1]:04X}" for sock in (listener, client))
                row = f"header\n0: {pair} 01 000000FF:00000000"
                with patch.object(shutdown.Path, "read_text", return_value=row):
                    self.assertEqual(shutdown.send_queues([(client, None, None)]), [255])
                for wrong in (row.replace("FF", "00"), row.replace(" 01 ", " 04 "), "header"):
                    with patch.object(shutdown.Path, "read_text", return_value=wrong):
                        with self.assertRaisesRegex(ValueError, "queued output"):
                            shutdown.send_queues([(client, None, None)])

    def test_shutdown_one_peer_expires_early(self):
        first, a = socket.socketpair()
        second, b = socket.socketpair()
        status, host = socket.socketpair()
        with first, a, second, b, status, host:
            shutdown.check_grace([first, second], status, 0)
            b.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ValueError, "before release.*body deadline.*peer 2.*since origin"):
                shutdown.check_grace([first, second], status, 1, "body deadline", 0)
            host.sendall(b"failed")
            with self.assertRaisesRegex(ValueError, "after idle EOF.*host"):
                shutdown.check_grace([first], status, 0, "after idle EOF")

    def test_shutdown_late_observer_is_inconclusive(self):
        peer, other = socket.socketpair()
        status, host = socket.socketpair()
        with peer, other, status, host:
            other.shutdown(socket.SHUT_WR)
            # check_grace samples the clock before select and after waking.
            for woke, error, message in ((9.999, ValueError, "readable before release or deadline"),
                                         (10.0, TimeoutError, "inconclusive.*0.0 ms after.*peer 1"),
                                         (10.1, TimeoutError, "inconclusive.*100.0 ms after.*peer 1")):
                with self.subTest(woke=woke), patch.object(shutdown.time, "monotonic", side_effect=[9.5, woke]):
                    with self.assertRaisesRegex(error, message):
                        shutdown.check_grace([peer], status, 0, "body deadline", 9, 10)

    def test_shutdown_descriptors(self):
        samples = {"ready": ["runtime", "listener"],
                   "paused": ["runtime", "listener", "a", "a", "b", "c"],
                   "stopped": ["runtime"]}
        report = shutdown.socket_report(samples)
        self.assertEqual(report["paused"], {"descriptors": 6, "distinct": 5})
        samples["stopped"].append("a")
        with self.assertRaisesRegex(ValueError, "survived"):
            shutdown.socket_report(samples)

    def test_shutdown_write_boundary(self):
        with patch.object(shutdown, "LENGTH", 4):
            self.assertEqual(shutdown.body_prefix(io.BytesIO(b"wwww"), False), 4)
            self.assertEqual(shutdown.body_prefix(io.BytesIO(b"ww"), True), 2)
            for data, expire in ((b"", True), (b"wwww", True), (b"ww", False),
                                 (b"wwwww", False), (b"wx", True)):
                with self.subTest(data=data, expire=expire), self.assertRaises(ValueError):
                    shutdown.body_prefix(io.BytesIO(data), expire)
            # A server may end a reply that it gives up on with a reset. What came before counts.
            class Cut:
                def __init__(self, data):
                    self.parts = [data, None]

                def read(self, size):
                    if (part := self.parts.pop(0)) is None:
                        raise ConnectionResetError
                    return part

                read1 = read
            self.assertEqual(shutdown.body_prefix(Cut(b"ww"), True), 2)
            with self.assertRaises(shutdown.ShortWrite):
                shutdown.body_prefix(Cut(b"ww"), False)
            for expire in (False, True):
                with self.assertRaises(ConnectionResetError):
                    shutdown.body_prefix(Cut(b"wwww"), expire)

    def test_framing_order_and_diagnostics(self):
        inputs = framing.INPUTS
        self.assertEqual(len(set(inputs)), 48)
        self.assertEqual(inputs[0], ("request", "absent", "absent"))
        self.assertEqual(inputs[47], ("handoff", "invalid", "invalid"))
        expected = framing.observation(b"Empty\n" * 48)
        for i in range(48):
            changed = expected.copy()
            changed[i] = "Eof"
            with self.assertRaisesRegex(ValueError, f"line {i+1} {' '.join(inputs[i])}: expected Empty, got Eof"):
                framing.compare(changed, expected)
        for data in [b"Empty\n" * 47, b"Empty\n" * 49, b"Empty\n" * 47 + b"Empty #check\n"]:
            with self.assertRaises(ValueError):
                framing.observation(data)

    def test_expect_observer(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            quiet(reader, 0)
            writer.sendall(b"a")
            with self.assertRaisesRegex(ValueError, "premature upload"):
                quiet(reader, 0)
            writer.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ValueError, "closed during"):
                quiet(reader, 0)

    def test_partial_uploads(self):
        payload = bytes(range(251)) * 300
        reader = io.BytesIO(payload)
        prefix = upload_bytes(reader, 65536)
        self.assertEqual(prefix, 65536)
        self.assertEqual(upload_bytes(reader, len(payload), prefix), len(payload))
        self.assertEqual(upload_bytes(io.BytesIO(payload[:-1]), len(payload)), len(payload) - 1)
        with self.assertRaisesRegex(ValueError, "65536"):
            upload_bytes(io.BytesIO(payload[:65536] + payload[:100]), len(payload))

    def test_rejected_205_close(self):
        class Reset:
            def read(self, n):
                raise ConnectionResetError

        malformed = self.cases["client-api.nonempty-reset"]
        self.assertTrue(malformed["holdOpen"])
        observe_client_close(Reset(), malformed)
        observe_client_close(io.BytesIO(), malformed)
        with self.assertRaises(ConnectionResetError):
            observe_client_close(Reset(), self.cases["client-api.close"])
        with self.assertRaisesRegex(ValueError, "unexpected request"):
            observe_client_close(io.BytesIO(b"G"), malformed)

    def test_post_observation(self):
        case = self.cases["client-api.sections"]
        head = b"POST /1 HTTP/1.1\r\nHost: 127.0.0.1:1234\r\nContent-Length: 5\r\n"
        raw = head + b"X-Test: one\r\nX-Test: two\r\n\r\na\x00\xff\r\n"
        observe_request(io.BytesIO(raw), 1234, 1, "POST", case["request"])
        for bad in (raw[:-1], raw.replace(b"one", b"two"), raw.replace(b"5", b"6"),
                    raw.replace(b"X-Test: one", b"Transfer-Encoding: chunked\r\nX-Test: one")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                observe_request(io.BytesIO(bad), 1234, 1, "POST", case["request"])

    def test_admission(self):
        grant, deny = [s["expect"] for s in self.cases["admission.overlap"]["steps"][:2]]
        interim = b"HTTP/1.1 100 Continue\r\n"
        final = b"HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n"
        close = b"Connection: Close\r\n\r\n"
        reply(io.BytesIO(interim + b"\r\n"), grant)
        reply(io.BytesIO(final + close), deny)
        for image, expected in ((interim + b"Content-Length: 0\r\n\r\n", grant),
                                (interim + b"\r\n" + final + close, deny),
                                (final + b"\r\n", deny)):
            with self.subTest(image=image), self.assertRaises(ValueError):
                reply(io.BytesIO(image), expected)

    def test_producer_release(self):
        class SplitReader(io.BytesIO):
            def read(self, n=-1):
                return super().read(min(n, 1))

        ok = self.cases["admission.producer"]["steps"]
        fail = self.cases["admission.producer-abort"]["steps"]
        self.assertEqual(ok[5]["finish"], "bc")
        self.assertTrue(fail[5]["abort"])
        for step, data in ((ok[5], b"bc"), (fail[5], b"")):
            self.assertEqual(admission_step(None, SplitReader(data), step, 2), 0)
            with self.assertRaises(ValueError):
                admission_step(None, SplitReader(data + b"!"), step, 2)
        for wrong in (b"b", b"cb", b""):
            with self.assertRaises(ValueError):
                admission_step(None, SplitReader(wrong), ok[5], 2)
        with self.assertRaisesRegex(ValueError, "outstanding length"):
            admission_step(None, SplitReader(b"bc"), ok[5], 3)

    def test_early_producer(self):
        steps = self.cases["admission.producer"]["steps"]
        head = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 3\r\n\r\n"
        for extra in (b"", b"b"):
            a, b = socket.socketpair()
            with a, b, a.makefile("rb", buffering=0) as reader:
                a.settimeout(1)
                b.sendall(head + b"a" + extra)
                left = admission_step(a, reader, steps[0], None)
                self.assertEqual(left, 2)
                if not extra:
                    self.assertEqual(admission_step(a, reader, {"quietMs": 0}, left), left)
                    b.shutdown(socket.SHUT_WR)
                with self.assertRaisesRegex(ValueError, "before release"):
                    admission_step(a, reader, {"quietMs": 0}, left)

    def test_requires_framing(self):
        expected = self.cases["stream.fixed"]["expect"][0]
        for fields in (b"", b"Content-Length: 4\r\n", b"Content-Length: 3\r\n" * 2,
                       b"Transfer-Encoding: chunked\r\nContent-Length: 3\r\n"):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                reply(io.BytesIO(b"HTTP/1.1 200 OK\r\n" + fields + b"\r\na\r\n"), expected)

    def test_abort_has_no_success_marker(self):
        expected = self.cases["stream.abort"]["expect"][0]
        partial = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"
        for extra in (b"0\r\n\r\n", b"HTTP/1.1 500 Error\r\n\r\n"):
            reader = io.BytesIO(partial + extra)
            reply(reader, expected)
            with self.assertRaises(ValueError):
                equal(reader.read(1), b"", "EOF")

    def test_streaming_metadata(self):
        status = b"HTTP/1.1 200 OK\r\n"
        head = self.cases["stream.head"]["expect"][0]
        reply(io.BytesIO(status + b"\r\n"), head)
        for field in (b"Transfer-Encoding: chunked", b"Content-Length: 0"):
            with self.assertRaises(ValueError):
                reply(io.BytesIO(status + field + b"\r\n\r\n"), head)
        ordinary = self.cases["stream.no-offer"]["expect"][0]
        with self.assertRaisesRegex(ValueError, "Trailer"):
            reply(io.BytesIO(status + b"Content-Length: 3\r\nTrailer: X-End\r\n\r\na\r\n"), ordinary)

    def test_swallowed_overrun(self):
        expected = self.cases["stream.over"]["expect"][0]
        prefix = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\na"
        for unwanted in (b"bc", b"b", b"HTTP/1.1 200 OK\r\n"):
            reader = io.BytesIO(prefix + unwanted)
            reply(reader, expected)
            with self.assertRaises(ValueError):
                equal(reader.read(1), b"", "EOF")

    def test_slot_recovery_orders(self):
        for slots in (None, 2):
            self.assertEqual(list(suite.run.recovery_schedules(slots)), [])
        for slots in (3, 8, 128, 256):
            orders = list(suite.run.recovery_schedules(slots))
            self.assertEqual(len(orders), 8)
            self.assertEqual(set(orders), {(i, (a, b)) for i in range(2)
                                          for a in (True, False) for b in (True, False)})

    def test_release_observer(self):
        # A single slot may go to either queued peer. Readability alone
        # selects a candidate, which still needs a complete response.
        a, b = socket.socketpair()
        with a, b:
            peers = [a, b]
            suite.run.waiting(peers, 0, 0)
            with self.assertRaisesRegex(ValueError, "readable queued"):
                suite.run.waiting(peers, 0, 1)
            a.sendall(b"b")
            self.assertIs(suite.run.waiting(peers, 1, 1), b)
            with self.assertRaisesRegex(ValueError, "readable queued"):
                suite.run.waiting(peers, 0, 0)
            b.sendall(b"a")
            with self.assertRaisesRegex(ValueError, "readable queued"):
                suite.run.waiting(peers, 1, 1)

    def test_paused_output(self):
        def message(body):
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body
        large, small = b"abcde", b"x\0\xff"
        suffix = large[1:] + message(small)
        complete = suffix + message(large) + message(small)
        finish_pipeline(io.BytesIO(complete), large, small, 2)
        for wrong in (complete[1:], complete[:-1], complete+b"!", complete.replace(b"bcde", b"bcdf", 1),
                      suffix+message(small)+message(large), suffix+message(large)+message(b"bad")):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                finish_pipeline(io.BytesIO(wrong), large, small, 2)

    def test_wrong_block_same_length(self):
        expected = {"status": 200, "length": 16384}
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 16384\r\n\r\n"
        data = b"A" * 8192 + b"B" * 8192
        reply(io.BytesIO(head + data), expected, data)
        with self.assertRaisesRegex(ValueError, "offset 8192"):
            reply(io.BytesIO(head + b"A" * 16384), expected, data)

    def test_request_line_splits(self):
        case = self.cases["server.request-line"]
        schedules = list(suite.run.request_lines(case))
        expected = {}
        for key in ("valid", "invalid"):
            for text in case[key]:
                line = wire(text) + b"\r\n"
                expected[line + wire(case["fields"] + case["next"])] = set(range(len(line) + 1))
        for _, prefix, suffix, replies in schedules:
            expected[prefix + suffix].remove(len(prefix))
            if (prefix + suffix).startswith((b"GET / HTTP/1.1\r\n", b"GET / HTTP/1.2\r\n")):
                self.assertEqual([(r["status"], r["data"]) for r in replies], [(200, "Hello World!"), (200, "")])
            else:
                self.assertEqual(replies, [{"status": 400, "length": 0, "data": "", "fields": {"connection": "close"}}])
        self.assertFalse(any(expected.values()))

    def test_split_oracle(self):
        case = self.cases["server.chunk-trailer-reuse"]
        self.assertEqual(wire(case["body"]), b"3\r\na\r\n\r\n0\r\nX-Note:end\r\n\r\n")
        first, second = case["expect"]
        echo = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nX-Observed-Note: yes\r\n\r\na\r\n"
        tail = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\nHello World!"
        for image in (echo[:-1] + tail, echo + b"x" + tail, echo + tail[:-1],
                      echo.replace(b"yes", b"no") + tail):
            with self.assertRaises(ValueError):
                reader = io.BytesIO(image)
                reply(reader, first)
                reply(reader, second)
        reader = io.BytesIO(echo + tail)
        reply(reader, first)
        reply(reader, second)
        self.assertEqual(reader.read(), b"")


class SuiteTests(unittest.TestCase):
    def setUp(self):
        self.adapter = {"profiles": ["server"], "command": ["./candidate"]}
        self.config = {"version": 1, "candidates": [{"name": "demo", "adapters": [self.adapter]}]}

    def report(self, required=()):
        return suite.report(json.dumps(self.config).encode(), CASES.read_bytes(), required)

    def test_manifest_validation_precedes_launch(self):
        with patch("run.observe") as observer:
            with self.assertRaisesRegex(ValueError, "missing required"):
                self.report(["expect"])
            for profiles in ([], ["server", "server"], ["server", "unknown"]):
                self.adapter["profiles"] = profiles
                with self.assertRaises(ValueError):
                    self.report()
            with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
                suite.report(b'{"version": 1, "version": 1}', CASES.read_bytes(), ())
            observer.assert_not_called()

    def test_servers_only_excludes_client_commands_and_requires_every_server(self):
        self.adapter["profiles"] = list(suite.run.PROFILES)
        self.config["candidates"][0].update(requestBody=["read"], serverHandoff=["switch"], source=["upload"])
        self.config["candidates"].append(dict(name="other", adapters=[], source=["other"]))
        selected = suite.server_config(self.config, ["demo"])
        [candidate] = selected["candidates"]
        self.assertEqual(set(candidate), {"name", "adapters", "requestBody", "serverHandoff"})
        self.assertEqual(candidate["adapters"][0]["profiles"],
                         ["server", "storage", "stream", "admission", "pressure", "shutdown"])
        self.assertIn("client", self.adapter["profiles"])
        with self.assertRaisesRegex(ValueError, "missing required servers"):
            suite.server_config(self.config, ["demo", "missing"])

    def test_servers_only_fails_closed_before_launch(self):
        def check(message, required=()):
            with self.assertRaisesRegex(ValueError, message):
                suite.report(json.dumps(self.config).encode(), CASES.read_bytes(), required, servers=["demo"])
        with patch("run.observe") as observer:
            check("cannot be combined", ["client"])
            check("missing required profiles")
            self.adapter["profiles"] = list(suite.run.PROFILES)
            check("missing required server handoff")
            self.config["candidates"][0]["serverHandoff"] = ["switch"]
            check("missing required request body")
            observer.assert_not_called()

    def test_pressure_slots(self):
        with patch("run.observe") as observer:
            for profiles, slots in [(["server"], 8), (["pressure", "stream"], 8), (["pressure"], None),
                                    (["pressure"], True), (["pressure"], 1), (["pressure"], 257)]:
                self.adapter.update(profiles=profiles, slots=slots)
                with self.assertRaisesRegex(ValueError, "invalid pressure slots"):
                    self.report()
            observer.assert_not_called()
        self.adapter["slots"] = 8
        def observe(profile, cases, command, port):
            self.assertEqual(cases[0]["slots"], 8)
            yield dict(id=cases[0]["id"], passed=True, schedules=2)
        with patch("run.observe", observe):
            rows = self.report(["pressure"])["candidates"]["demo"]
            row = next(r for r in rows if r["profile"] == "pressure")
            self.assertEqual((row["slots"], row["passedSchedules"]), (8, 2))

    def test_required_candidate_cannot_disappear_or_drop_a_profile(self):
        with patch("run.observe") as observer:
            for name, problem in (("missing", "missing required candidates"), ("demo", "missing required profiles")):
                with self.assertRaisesRegex(ValueError, problem):
                    suite.report(json.dumps(self.config).encode(), CASES.read_bytes(), [], [name])
            observer.assert_not_called()
        self.config["candidates"].append({"name": "full", "adapters": [
            {"profiles": list(suite.run.PROFILES), "command": ["./all"]}]})
        self.assertEqual(set(suite.plans(self.config, ["server"], ["full"])), {"demo", "full"})

    def test_required_reads_validated_before_launch(self):
        candidate = self.config["candidates"][0]
        with patch("run.observe") as observer, patch("window.check") as checker:
            with self.assertRaisesRegex(ValueError, "missing required controlled reads"):
                suite.plans(self.config, [], [], ["demo"])
            candidate["controlledReads"] = ["probe"]
            with self.assertRaisesRegex(ValueError, "missing required controlled reads"):
                suite.report(json.dumps(self.config).encode(), CASES.read_bytes(), [], reads=["other"])
            for invalid in ("probe", [], [""], None):
                candidate["controlledReads"] = invalid
                with self.assertRaisesRegex(ValueError, "controlledReads argument array"):
                    self.report()
            observer.assert_not_called()
            checker.assert_not_called()

    def test_read_modes_use_reported_vectors_and_separate_totals(self):
        candidate = self.config["candidates"][0]
        candidate.update(adapters=[], controlledReads=["probe"])
        vectors = json.loads(CASES.read_bytes())
        vectors["cases"] = [c for c in vectors["cases"] if not c["id"].startswith("eof.")
                            or c["id"] == "eof.fixed"]
        with patch("window.subprocess.run") as execute:
            for sequence in (window.schedules, window.endings):
                self.assertTrue(list(sequence(vectors["cases"])))
            execute.side_effect = [subprocess.CompletedProcess(["probe"], 0,
                stdout="".join(answer + "\n" for _, _, answer in sequence(vectors["cases"])).encode())
                for sequence in (window.schedules, window.endings)]
            report = suite.report(json.dumps(self.config).encode(), json.dumps(vectors).encode(), [], reads=["demo"])
        self.assertEqual(report["passedReadSchedules"], 85 + 168)
        self.assertEqual(report["passedSchedules"], 0)
        self.assertEqual(report["untestedProfiles"], len(suite.run.PROFILES))
        self.assertEqual((report["failedReadModes"], report["untestedReadModes"]), (0, 0))

    def test_read_failure_does_not_mask_other_mode(self):
        self.config["candidates"][0].update(adapters=[], controlledReads=["probe"])
        with patch("window.check", side_effect=[subprocess.TimeoutExpired("probe", 60), 1572]):
            result = self.report()
        self.assertEqual(result["failedReadModes"], 1)
        self.assertEqual(result["failedProfiles"], 0)
        first, second = result["controlledReads"]["demo"]
        self.assertIn("timed out", first["error"])
        self.assertEqual(second["status"], "passed")
        self.assertEqual(result["passedReadSchedules"], 1572)

    def test_real_pressure_requires_queued_bytes_and_partial_delivery(self):
        host = b" HTTP/1.1\r\nHost: 127.0.0.1:12345\r\n\r\n"
        image = pipeline_pressure.batch(host)
        self.assertEqual(len(image), 60455)
        def observed(data, queued=3000, line="timeout 0 0 600000"):
            return pipeline_pressure.verify("stopped", 600, image, data, 0, 2048, queued, line)
        row = observed(image[:8096])
        self.assertEqual((row.heads_visible, row.heads_received), (1, 2))
        for bad in (image, image[:8095] + b"!", image[:32]):
            with self.assertRaises(ValueError):
                observed(bad)
        with self.assertRaises(ValueError):
            observed(image[:8096], queued=0)
        for outcome in ("timeout 0 1 600000", "timeout 1 0 600000", "timeout 0 0 100", "timeout 0 0 3000000"):
            with self.assertRaises(ValueError):
                observed(image[:8096], line=outcome)
        with self.assertRaises(ValueError):
            pipeline_pressure.verify("resume", 4000, image, image, len(image), len(image), 10, "complete 8 1 50000")

    def test_switch_failure_observes_error_and_owner(self):
        wire = switch_failure.REQUESTS["connect"].hex()
        case = switch_failure.Case("connect", 1, None, b"HTTP", "read")
        switch_failure.observe(case, f"read 4 1 1 {wire}")
        for changed in ("refused 4 1 1", "read 4 0 1", "read 4 1 2", "read 3 1 1"):
            with self.assertRaises(ValueError):
                switch_failure.observe(case, f"{changed} {wire}")
        sent = switch_failure.Case("connect", 1, 1, switch_failure.GRANTS["connect"], "write")
        switch_failure.observe(sent, "write 0 1 1 43")
        with self.assertRaises(ValueError):
            switch_failure.observe(sent, "write 0 1 1 434f")
        with self.assertRaises(ValueError):
            switch_failure.observe(sent, "write 1 1 1 43")

    def test_require_switch_failure(self):
        with self.assertRaisesRegex(ValueError, "missing required switch failure"):
            suite.plans(self.config, [], [], switch_failures=["demo"])
        self.config["candidates"][0].update(adapters=[], switchFailure=["probe"])
        with patch("switch_failure.check", side_effect=ValueError("lost error")):
            result = self.report()
        self.assertEqual(result["failedSwitchFailures"], 1)
        self.assertEqual(result["switchFailures"]["demo"]["error"], "lost error")

    def test_require_pipeline_pressure(self):
        with self.assertRaisesRegex(ValueError, "missing required pipeline pressure"):
            suite.plans(self.config, [], [], pipeline_pressure=["demo"])
        self.config["candidates"][0].update(adapters=[], pipelinePressure=["probe"])
        with patch("pipeline_pressure.check", side_effect=ValueError("no queue")):
            result = self.report()
        self.assertEqual(result["failedPipelinePressureTests"], 1)
        self.assertEqual(result["pipelinePressureTests"]["demo"]["error"], "no queue")
        self.assertEqual(result["untestedPipelineWrites"], 1)

    def test_write_probe_checks_the_actual_prefix_and_ownership(self):
        case = pipeline_write.Case(1, len(pipeline_write.HEAD))
        wire = pipeline_write.HEAD.hex()
        pipeline_write.observe(case, f"0 0 0 0 {wire}")
        for altered in [f"0 1 0 0 {wire}", f"0 0 1 0 {wire}", f"0 0 0 1 {wire}",
                        f"0 0 0 0 {wire}47", f"0 0 0 0 {wire[:-2]}", f"0 0 0 0 {wire * 2}"]:
            with self.assertRaises(ValueError):
                pipeline_write.observe(case, altered)

    def test_require_pipeline_writes(self):
        with self.assertRaisesRegex(ValueError, "missing required pipeline write"):
            suite.plans(self.config, [], [], pipeline_writes=["demo"])
        self.config["candidates"][0].update(adapters=[], pipelineWrite=["probe"])
        with patch("pipeline_write.check", side_effect=ValueError("repeated bytes")):
            result = self.report()
        self.assertEqual(result["failedPipelineWrites"], 1)
        self.assertEqual(result["pipelineWrites"]["demo"]["error"], "repeated bytes")
        self.assertEqual(result["untestedPipelines"], 1)

    def test_pipeline_switch_requires_its_own_adapter(self):
        with self.assertRaisesRegex(ValueError, "missing required pipeline handoff"):
            suite.plans(self.config, [], [], pipeline_switches=["demo"])
        self.config["candidates"][0].update(adapters=[], pipelineHandoff=["probe"])
        with patch("pipeline_handoff.check", side_effect=ValueError("extra write")):
            result = self.report()
        self.assertEqual(result["failedPipelineHandoffs"], 1)
        self.assertEqual(result["pipelineHandoffs"]["demo"]["error"], "extra write")
        self.assertEqual(result["untestedPipelines"], 1)

    def test_pipeline_switch_observes_retirement(self):
        case = next(c for c in pipeline_handoff.schedules() if c.name == "surplus")
        line = f"2 1 0 blocked {case.width} - {pipeline_handoff.REQUESTS.hex()}"
        pipeline_handoff.observe(case, line)
        with self.assertRaisesRegex(ValueError, "unexpected write"):
            pipeline_handoff.observe(case, line + "43")
        with self.assertRaisesRegex(ValueError, "expected"):
            pipeline_handoff.observe(case, "1" + line[1:])

    def test_pipeline_requires_its_own_adapter(self):
        with self.assertRaisesRegex(ValueError, "missing required pipeline"):
            suite.plans(self.config, [], [], pipelines=["demo"])
        self.config["candidates"][0].update(adapters=[], pipeline=["probe"])
        with patch("pipeline.check", side_effect=ValueError("premature reuse")):
            result = self.report()
        self.assertEqual(result["failedPipelines"], 1)
        self.assertEqual(result["pipelines"]["demo"]["error"], "premature reuse")
        self.assertEqual(result["untestedSources"], 1)

    def test_request_body_requires_its_own_adapter(self):
        with self.assertRaisesRegex(ValueError, "missing required request body"):
            suite.plans(self.config, [], [], request_bodies=["demo"])
        self.config["candidates"][0].update(adapters=[], requestBody=["probe"])
        with patch("request_body.check", side_effect=ValueError("premature reuse")):
            result = self.report()
        self.assertEqual(result["failedRequestBodies"], 1)
        self.assertEqual(result["requestBodies"]["demo"]["error"], "premature reuse")
        self.assertEqual(result["untestedSources"], 1)

    def test_source_requires_its_own_adapter(self):
        with self.assertRaisesRegex(ValueError, "missing required source"):
            suite.plans(self.config, [], [], sources=["demo"])
        self.config["candidates"][0].update(adapters=[], source=["probe"])
        with patch("source.check", side_effect=ValueError("extra read")):
            result = self.report()
        self.assertEqual(result["failedSources"], 1)
        self.assertEqual(result["sources"]["demo"]["error"], "extra read")
        self.assertEqual(result["untestedDownloads"], 1)

    def test_source_cursor_is_separate_from_wire(self):
        cases = list(source.schedules())
        self.assertEqual(len(set(cases)), len(cases))
        fixed = source.Case(2, 2, 4, 17, False)
        over = source.Case(None, 2, 4, 17, False)
        full = source.Case(None, 2, 2, 17, False)
        refused = source.Case(None, 2, 4, 17, True, True)
        for case, body, expected in ((fixed, b"ab", "200 2 1 2"),
                                     (over, b"2\r\nab\r\n", "0 3 0 0"),
                                     (full, b"2\r\nab\r\n0\r\n\r\n", "200 2 1 2"),
                                     (refused, b"", "413 0 0 2")):
            self.assertIn(case, cases)
            self.assertEqual(case.oracle(8080)[1:], (body, expected))

    def test_download_required_and_distinct_from_buffered(self):
        with self.assertRaisesRegex(ValueError, "missing required download"):
            suite.plans(self.config, [], [], downloads=["demo"])
        self.config["candidates"][0].update(adapters=[], download=["probe"])
        with patch("download.check", side_effect=ValueError("late write")):
            result = self.report()
        self.assertEqual(result["failedDownloads"], 1)
        self.assertEqual(result["downloads"]["demo"]["error"], "late write")
        self.assertEqual(result["untestedReadModes"], 2)

    def test_download_detects_buffering_and_missing_trailer_terminator(self):
        cases = list(download.schedules())
        self.assertEqual(len({label for label, _, _ in cases}), len(cases))
        with patch("download.subprocess.run") as run:
            lines = [result for _, _, result in cases]
            for prefix, change in [("fixed ", "buffer"), ("chunked ", "publish")]:
                answers = lines.copy()
                for i, (label, _, result) in enumerate(cases):
                    status, data, count, first, fetched, *tail = result.split()
                    if not label.startswith(prefix) or "width=1 " not in label:
                        continue
                    if change == "buffer" and status == "200" and int(first) < int(fetched):
                        first = fetched
                    elif change == "publish" and status == "failed" and data == download.DATA.hex():
                        status = "200"
                    else:
                        continue
                    answers[i] = " ".join([status, data, count, first, fetched, *tail])
                    break
                self.assertNotEqual(answers, lines)
                run.return_value.stdout = ("\n".join(answers) + "\n").encode()
                with self.assertRaisesRegex(ValueError, prefix):
                    download.check(["probe"])

    def test_server_handoff_requires_its_own_adapter(self):
        with self.assertRaisesRegex(ValueError, "missing required server handoff"):
            suite.plans(self.config, [], [], server_switches=["demo"])
        self.config["candidates"][0].update(adapters=[], serverHandoff=["probe"])
        with patch("server_handoff.check", side_effect=ValueError("early owner")):
            result = self.report()
        self.assertEqual(result["failedServerHandoffs"], 1)
        self.assertEqual(result["untestedHandoffs"], 1)
        self.assertEqual(result["serverHandoffs"]["demo"]["error"], "early owner")
        with patch("server_handoff.check", return_value=1522):
            result = self.report()
        self.assertEqual(result["passedServerHandoffSchedules"], 1522)
        self.assertEqual(result["passedSchedules"] + result["passedHandoffSchedules"], 0)

    def test_tunnel_and_close_policy_are_independent(self):
        with self.assertRaisesRegex(ValueError, "missing required close policy"):
            suite.plans(self.config, [], [], close_policies=["demo"])
        with self.assertRaisesRegex(ValueError, "missing required tunnel"):
            suite.plans(self.config, [], [], tunnels=["demo"])
        self.config["candidates"][0].update(adapters=[], tunnel=["probe"], closePolicy=["probe", "--handoff"])
        with patch("tunnel.check", return_value=50), patch("close_policy.check", side_effect=ValueError("101")):
            result = self.report()
        self.assertEqual(result["untestedHandoffs"], 1)
        self.assertEqual(result["failedClosePolicies"], 1)
        self.assertEqual(result["closePolicies"]["demo"]["error"], "101")
        self.assertEqual(result["passedTunnelSchedules"], 50)

    def test_handoff_is_independent_and_can_be_required(self):
        with self.assertRaisesRegex(ValueError, "missing required handoff"):
            suite.plans(self.config, [], [], switches=["demo"])
        self.config["candidates"][0].update(adapters=[], handoff=["probe"])
        with patch("handoff.check", side_effect=ValueError("dropped byte")):
            report = self.report()
        self.assertEqual(report["failedHandoffs"], 1)
        self.assertEqual(report["untestedReadModes"], 2)
        self.assertEqual(report["handoffs"]["demo"]["error"], "dropped byte")
        with patch("handoff.check", return_value=1841):
            report = self.report()
        self.assertEqual(report["passedHandoffSchedules"], 1841)
        self.assertEqual(report["passedSchedules"] + report["passedReadSchedules"], 0)

    def test_untested_is_distinct_from_passed(self):
        def successful(profile, cases, command, port):
            for case in cases:
                yield dict(id=case["id"], passed=True, schedules=1)

        with patch("run.observe", successful):
            result = self.report(["server"])
        rows = result["candidates"]["demo"]
        self.assertEqual(result["failedProfiles"], 0)
        self.assertEqual(result["untestedProfiles"], len(rows) - 1)
        self.assertEqual(result["untestedReadModes"], 2)
        self.assertEqual(rows[0]["status"], "passed")
        self.assertEqual(rows[0]["untested"], [])
        self.assertEqual(result["passedSchedules"], len(rows[0]["results"]))
        self.assertTrue(all(r["status"] == "untested" and r["untested"] for r in rows[1:]))

    def test_failure_preserves_unrun_cases(self):
        def broken(profile, cases, command, port):
            if profile == "server":
                yield dict(id=cases[0]["id"], passed=False, error="short")
            else:
                raise OSError("startup")

        self.adapter["profiles"].append("storage")
        with patch("run.observe", broken):
            result = self.report()
        first, second = result["candidates"]["demo"][:2]
        self.assertEqual(result["failedProfiles"], 2)
        self.assertEqual(first["results"][0]["error"], "short")
        self.assertTrue(first["untested"])
        self.assertEqual(second["error"], "startup")
        self.assertTrue(second["untested"])
        self.assertEqual(result["passedSchedules"], 0)

    def test_empty_observer_fails(self):
        with patch("run.observe", return_value=(x for x in ())):
            self.assertEqual(self.report()["failedProfiles"], 1)


if __name__ == "__main__":
    unittest.main()
