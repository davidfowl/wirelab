"""Controls for the slow-reader checks. No socket or server needed."""
from copy import deepcopy
import io
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from conformance import writer_pressure as driver
from spec.vigil.check import HERE, judge_producer, judge_writer
from tests.server.writer_pressure import producer
from tests.server.writer_pressure.producer import CHUNK, prefix


class Wire(TestCase):
    def test_every_pattern_phase(self):
        # At offset 655360 the first observer ran out of expected bytes.
        # Compare all 251 block rotations to one continuously repeated pattern.
        length = driver.PERIOD * driver.BLOCK + 1
        data = bytes(range(251)) * (length // 251) + b"\x00"
        with patch.object(driver, "LENGTH", length):
            self.assertEqual(driver.body(io.BytesIO(data)), length)

    def test_short_or_overcomplete(self):
        with patch.object(driver, "LENGTH", 5):
            for expires, data in ((False, b"\0\1"), (True, b""), (True, bytes(range(5))),
                                  (True, b"\0\1HTTP/1.1 200 OK\r\n"), (False, b"\0\1\1\3\4")):
                with self.subTest(data=data), self.assertRaises(ValueError):
                    if expires:
                        driver.cut(io.BytesIO(data), reset=False)
                    else:
                        driver.body(io.BytesIO(data))
            self.assertEqual(driver.cut(io.BytesIO(bytes(range(4))), reset=False), 4)

    def test_cut_matches_observed_end(self):
        # A reset is expected only if the kernel lost the server's socket.
        def read(data, ended_by_reset, expected_reset):
            reader = Mock()
            reader.read.side_effect = [data, ConnectionResetError() if ended_by_reset else b""]
            return driver.cut(reader, expected_reset)

        with patch.object(driver, "LENGTH", 5):
            for reset in (False, True):
                self.assertEqual(read(bytes(range(4)), reset, reset), 4)
                with self.assertRaisesRegex(ValueError, "reset seen by the client"):
                    read(bytes(range(4)), reset, not reset)
                for data in (b"", bytes(range(5)), bytes(range(6)), b"oops"):
                    with self.subTest(reset=reset, data=data), self.assertRaises(ValueError):
                        read(data, reset, reset)

    def test_match_both_endpoints(self):
        table = ("header\n0: 0100007F:0050 0100007F:1234 04 00000010:00000000\n"
                 "1: 0100007F:0050 0100007F:1235 01 00000020:00000000\n"
                 "2: 0100007F:1235 0100007F:0050 01 00000000:00000020\n")
        self.assertEqual(driver.tcp(table, (80, 0x1235)), ("01", 32))
        self.assertEqual(driver.tcp(table, (80, 0x1236)), (None, 0))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            driver.tcp(table + table.splitlines(keepends=True)[2], (80, 0x1235))

    def test_deadline_needs_two_observations(self):
        def witness(last_open, end, terminal):
            with (patch.object(driver.time, "monotonic", side_effect=[1, last_open, last_open, 2, 2, end]),
                  patch.object(driver.time, "sleep"),
                  patch.object(driver, "sample", side_effect=[("01", 10), terminal])):
                return driver.expire(None, 0, 0)

        for terminal, reset in ((("04", 10), False), ((None, 0), True)):
            self.assertEqual(witness(1.95, 2.7, terminal), (1.95, 2.7, reset))
            for low, high in ((1.949, 2.1), (1.96, 2.701)):
                with self.subTest(reset=reset, low=low, high=high), self.assertRaises(ValueError):
                    witness(low, high, terminal)
            with patch.object(driver, "sample", return_value=terminal), self.assertRaises(ValueError):
                now = driver.time.monotonic()
                driver.expire(None, now, now)


class Ordering(TestCase):
    def test_recordings_and_mutations(self):
        rows = [json.loads(line) for line in (HERE / "traces/writer_pressure.jsonl").read_text().splitlines()]
        self.assertEqual([row["server"] for row in rows], ["Blood", "Rattle", "C#"])
        for row in rows:
            judge_writer(row["observations"])
        for i, event in ((0, "whole"), (1, "eof"), (1, "independent")):
            with self.subTest(event=event), self.assertRaises(ValueError):
                cases = deepcopy(rows[0]["observations"])
                cases[i]["events"].remove(event)
                judge_writer(cases)


class Producer(TestCase):
    def test_csharp_runs_both_modes_and_retains_a_failed_judgment(self):
        with (patch.object(producer, "identity", return_value={"Http11.dll": "hash"}),
              patch.object(producer, "observe") as observe,
              patch.object(producer, "judge_producer", side_effect=ValueError("order")),
              patch("sys.stdout", new_callable=io.StringIO) as out):
            with self.assertRaisesRegex(ValueError, "order"):
                producer.run("C#", "Producer.dll")
        record = json.loads(out.getvalue())
        self.assertEqual(record["failure"], "ValueError")
        self.assertEqual([r["mode"] for r in record["observations"]], ["timeout", "cancel"])
        self.assertEqual([call.args for call in observe.call_args_list],
                         [(["dotnet", "Producer.dll", "--outcomes"], cancel) for cancel in (False, True)])
        self.assertTrue(all(call.kwargs["reset"] for call in observe.call_args_list))

    def test_partial_observation_survives_a_timeout(self):
        def stalled(command, cancel, reset, row):
            row["events"].append("queued")
            raise TimeoutError

        with (patch.object(producer, "identity", return_value={}),
              patch.object(producer, "observe", side_effect=stalled),
              patch("sys.stdout", new_callable=io.StringIO) as out):
            with self.assertRaises(TimeoutError):
                producer.run("Blood", "checks")
        record = json.loads(out.getvalue())
        self.assertEqual(record["failure"], "TimeoutError")
        self.assertEqual(record["observations"], [{"mode": "timeout", "events": ["queued"]}])

    def test_unfinished_chunks(self):
        for end in (8, len(CHUNK) - 1, len(CHUNK), len(CHUNK) + 5):
            data = (CHUNK * 2)[:end]
            self.assertEqual(prefix(io.BytesIO(data[8:]), data[:8]), end)
        for data in (CHUNK[:7], CHUNK + b"0\r\n\r\n", CHUNK + b"HTTP/1.1 200 OK\r\n", CHUNK[:8] + b"y"):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                prefix(io.BytesIO(data[8:]), data[:8])

    def test_end_of_a_cut_reply(self):
        # C# and Rattle reset. Blood closes. Check the bytes before the reset too.
        def read(data, ended_by_reset, expected_reset):
            reader = Mock(spec=["read"])
            reader.read.side_effect = [data, ConnectionResetError() if ended_by_reset else b""]
            return prefix(reader, CHUNK[:8], expected_reset)

        for reset in (False, True):
            self.assertEqual(read(CHUNK[8:20], reset, reset), 20)
            with self.assertRaisesRegex(ValueError, "reset seen by the client"):
                read(CHUNK[8:20], reset, not reset)
            with self.assertRaisesRegex(ValueError, "unexpected stream bytes"):
                read(b"y", reset, reset)

    def test_producer_controls(self):
        line = (HERE / "traces/producer_exit.jsonl").read_text().splitlines()[0]
        for mode, mark, wrong in ((0, "refused(2)", "refused(1)"), (0, "entered", "release"),
                                  (1, "cancelled", "timeout"), (1, "expired", "drained")):
            with self.subTest(mark=mark), self.assertRaises(ValueError):
                rows = json.loads(line)["observations"]
                events = rows[mode]["events"]
                events[events.index(mark)] = wrong
                judge_producer(rows)
        for mode, key, wrong in ((0, "first_ms", 1949), (0, "last_ms", 2701), (0, "recovery_ms", 1001),
                                 (1, "first_ms", 249), (1, "last_ms", 1301), (1, "queued_bytes", [1, 0])):
            with self.subTest(key=key, mode=mode), self.assertRaises(ValueError):
                rows = json.loads(line)["observations"]
                rows[mode][key] = wrong
                judge_producer(rows)
