import unittest

from .history import SAMPLES, misses, read


class HistoryTests(unittest.TestCase):
    def test_first_get_windows(self):
        observed = {}
        total = 0
        for path in SAMPLES.glob("*.jsonl"):
            data = read(path)
            total += len(data["connections"])
            observed[path.stem] = [(m.connection, m.swap, m.next_connection) for m in misses(data)]
        self.assertEqual(total, 3051)
        self.assertEqual(observed, {
            "blood": [(73, 2, 83), (386, 15, 393), (387, 15, 394), (388, 15, 395)],
            "csharp-repeat": [(121, 4, 130), (436, 17, 442)],
            "rattle": [(386, 15, 394)],
            "blood-repeat": [], "csharp": [], "rattle-repeat": [],
        })

    def test_earlier_reconnect_on_another_client_is_insufficient(self):
        data = read(SAMPLES / "rattle.jsonl")
        # Connections 387–393 remain early. Only 394 is client 19's next one.
        data["processes"][15]["end"] = data["connections"][393][1]
        with self.assertRaisesRegex(ValueError, "reconnect outside stop window"):
            misses(data)

    def test_connect_before_stop(self):
        data = read(SAMPLES / "blood.jsonl")
        data["connections"][72][1] = data["processes"][2]["stop"] - 1
        with self.assertRaisesRegex(ValueError, "connect outside swap stop window"):
            misses(data)
