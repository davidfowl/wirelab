import os
import unittest

from .calibrate import MS, SAMPLES, measure, validate


def example(arrival, observed):
    return {d: [[arrival, observed] for _ in range(SAMPLES)] for d in ("out", "back")}


class Calibration(unittest.TestCase):
    def test_reader_delay_cannot_replace_packet_delay(self):
        late = example(1000, 25 * MS)
        validate(late, delayed=False)
        with self.assertRaises(ValueError):
            validate(late)

    def test_require_both_directions(self):
        data = example(10 * MS, 11 * MS)
        data["back"][-1] = [1000, 11 * MS]
        with self.assertRaises(ValueError):
            validate(data)
        del data["back"]
        with self.assertRaises(ValueError):
            validate(data)

    def test_keep_late_samples(self):
        data = example(10 * MS, 11 * MS)
        data["out"][-1] = [40 * MS, 50 * MS]
        self.assertEqual(validate(data), {"out": 10 * MS, "back": 10 * MS})
        with self.assertRaises(ValueError):
            validate(data, delayed=False)
        with self.assertRaises(ValueError):
            validate(example(21 * MS, 22 * MS))

    def test_incomplete_or_reversed_sample(self):
        for pair in ([True, 2], [10 * MS, 0], [-1, 0], [0], None):
            data = example(10 * MS, 11 * MS)
            data["out"][0] = pair
            with self.assertRaises(ValueError):
                validate(data)
        data = example(10 * MS, 11 * MS)
        data["back"].pop()
        with self.assertRaises(ValueError):
            validate(data)

    @unittest.skipUnless(os.environ.get("WIRELAB_DIRECT_UDP") == "1", "needs undelayed Linux loopback")
    def test_live_control(self):
        validate(measure(), delayed=False)
