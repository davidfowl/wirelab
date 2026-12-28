"""Check that the recorder follows actual I/O, including an altered order."""
from io import BytesIO
from unittest import TestCase

from conformance.test_continue_pipeline import ECHO, GRANT, HEALTH
from .record import Observer, observe, probe

HEAD = b"POST /echo HTTP/1.1\r\nHost: example.org\r\nContent-Length: 3\r\nExpect: 100-continue\r\n\r\n"


class Recorder(TestCase):
    def test_grant_requires_blank_line(self):
        observer = Observer(lambda _: None, BytesIO(GRANT[:-2] + b"X-Test: ok\r\n\r\n"))
        observer.send(HEAD[:-1])
        self.assertEqual(observer.marks, [])
        observer.send(HEAD[-1:])
        observer.readline(8194)
        observer.readline(8194)
        self.assertEqual(observer.marks, ["head"])
        observer.readline(8194)
        self.assertEqual(observer.marks, ["head", "grant"])

    def test_single_write_hides_early_content(self):
        observer = Observer(lambda _: None, BytesIO(GRANT + ECHO))
        observer.send(HEAD + probe.PAYLOAD)
        probe.run.reply(observer, {"status": 100})
        probe.run.reply(observer, {"status": 200, "length": 3}, probe.PAYLOAD)
        self.assertEqual(observer.marks, ["head", "body", "grant", "echo"])

    def test_status_alone_still_allows_the_same_echo(self):
        observer = Observer(lambda _: None, BytesIO(GRANT + ECHO))
        observer.send(HEAD)
        self.assertEqual(probe.run.line(observer), b"HTTP/1.1 100 Continue")
        observer.send(probe.PAYLOAD)
        self.assertEqual(probe.run.fields(observer), {})
        probe.run.reply(observer, {"status": 200, "length": 3}, probe.PAYLOAD)
        self.assertEqual(observer.marks, ["head", "body", "grant", "echo"])

    def test_short_reads(self):
        class OneByte(BytesIO):
            def read(self, size):
                return super().read(min(size, 1))

        marks = observe(lambda _: None, OneByte(GRANT + ECHO + HEALTH), HEAD,
                        (probe.PAYLOAD[:1], probe.PAYLOAD[1:] + probe.NEXT), "fixture")
        self.assertEqual(marks, ["head", "grant", "body", "echo"])

    def test_failed_exchange_has_no_record(self):
        for wire in [ECHO + HEALTH, GRANT * 2 + ECHO + HEALTH, GRANT + ECHO[:-1] + b"x" + HEALTH,
                     GRANT + ECHO, GRANT + ECHO + HEALTH + b"x"]:
            with self.subTest(wire=wire), self.assertRaises(ValueError):
                observe(lambda _: None, BytesIO(wire), HEAD, (probe.PAYLOAD + probe.NEXT,), "fixture")
