"""Offline controls for the proxy's view of one duplex exchange."""
from unittest import TestCase

from . import proxy

POST = "8 1 POST /first 127.0.0.1:1234 200 200\n"
GET = "8 2 GET /next 127.0.0.1:1234 204 204\n"
LINES = ["8 1 POST /first 200 200", "8 2 GET /next 204 204"]


class Proxy(TestCase):
    def test_reused_connection(self):
        lines = proxy.observations(POST + GET, 1234)
        self.assertEqual(lines, LINES)
        self.assertIsNone(proxy.validate(lines))

    def test_partial_log_is_retained_even_when_reuse_fails(self):
        for text, expected in (("", []), (POST, LINES[:1])):
            with self.subTest(text=text):
                lines = proxy.observations(text, 1234)
                self.assertEqual(lines, expected)
                with self.assertRaises(ValueError):
                    proxy.validate(lines)

    def test_both_requests_must_reach_the_selected_origin_once(self):
        for text in (POST + GET.rstrip(), POST + GET.replace("1234", "4321"), POST.replace("127.0.0.1", "127.0.0.2") + GET,
                     POST.replace("1234 200", "4321, 127.0.0.1:1234 502, 200") + GET):
            with self.subTest(text=text), self.assertRaises(ValueError):
                proxy.observations(text, 1234)

    def test_status_on_each_side(self):
        for index in (0, 1):
            for field in (5, 6):
                with self.subTest(index=index, field=field):
                    raw = [POST, GET]
                    parts = raw[index].split()
                    parts[field] = "502"
                    raw[index] = " ".join(parts) + "\n"
                    lines = proxy.observations("".join(raw), 1234)
                    self.assertEqual(lines[index].split()[field - 1], "502")
                    with self.assertRaises(ValueError):
                        proxy.validate(lines)

    def test_reconnect_or_wrong_exchange(self):
        for change in ("9 2 GET /next", "9 1 GET /next", "8 3 GET /next", "8 2 POST /next", "8 2 GET /first"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                proxy.validate([LINES[0], change + " 204 204"])

    def test_missing_repeated_or_out_of_order_requests(self):
        for lines in (LINES[1:], LINES[:1] * 2, LINES + LINES[1:], LINES[::-1]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                proxy.validate(lines)
