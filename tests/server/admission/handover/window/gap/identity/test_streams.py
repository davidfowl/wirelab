"""Synthetic slot handbacks for the ten-client Blood probe."""
import unittest

from .streams import normalize

PORTS = list(range(42001, 42011))


def wave():
    # Eight occupied slots. A releases slot 0 for the partial request,
    # then the oldest idle peer releases slot 1 for the waiting GET.
    return [f"10 {i} accept {PORTS[i]}" for i in range(8)] + [
        "11 1 admit 1", "12 1 reply 0", "13 1 idle 13",
        "20 0 reply 1", "21 0 leave 0", "22 0 accept 42009",
        "19 1 notice 0", "23 1 select 0", "24 1 probe 13",
        "25 1 retire 13", "26 1 leave 0", "27 1 accept 42010",
        "28 1 admit 1", "29 1 reply 0",
    ] + [f"30 {i} leave 0" for i in range(8)]


class Streams(unittest.TestCase):
    def test_handover(self):
        events = normalize(wave(), PORTS)
        self.assertEqual(events, normalize((line.encode() for line in wave()), PORTS))
        self.assertEqual(events[13:15], [[22, 0, 9, "accept", 9], [19, 1, 2, "notice", 0]])
        self.assertEqual(events[18:21], [[26, 1, 2, "leave", 0], [27, 1, 10, "accept", 10],
                                        [28, 1, 10, "admit", 1]])
        self.assertEqual(normalize(wave(), PORTS[::-1])[0], [10, 0, 10, "accept", 10])
        self.assertFalse(any(row[-1] in PORTS for row in events))

    def test_reject_ambiguous_identity(self):
        for ports in (PORTS[:-1], PORTS + [42011], PORTS[:-1] + [PORTS[0]], PORTS[:-1] + [0]):
            with self.subTest(ports=ports), self.assertRaises(ValueError):
                normalize(wave(), ports)

    def test_reject_bad_lifetimes(self):
        for index, change in [(0, "10 0 idle 10"), (1, "10 0 accept 42002"),
                              (1, "10 8 accept 42002"), (8, "9 1 admit 1"),
                              (13, "20 0 accept 42009"), (13, "22 0 accept 42001"),
                              (13, "22 0 accept 49999"), (13, "22 0 leave 0"),
                              (14, "19 1 unknown 0"), (14, "19 1 notice -1")]:
            lines = wave()
            lines[index] = change
            with self.subTest(change=change), self.assertRaises(ValueError):
                normalize(lines, PORTS)
        for lines in (wave()[:-1], wave() + ["31 1 reply 0"], wave() + wave()):
            with self.assertRaises(ValueError):
                normalize(lines, PORTS)
