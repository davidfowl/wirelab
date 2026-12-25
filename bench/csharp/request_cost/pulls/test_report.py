"""Controls for the distinction between fixed costs and costs per read."""
from unittest import TestCase, main

from report import BUILDS, GROUPS, extra_cost


class Attribution(TestCase):
    def check_cost(self, added_ns):
        pulls = {8192: 9, 1024: 65, 256: 257}
        cpu = {}
        for group in range(1, GROUPS + 1):
            for name in BUILDS:
                for width, calls in pulls.items():
                    # Common read cost, launch noise and an extra 16 µs per
                    # connection (one µs per request) on both Clock launches.
                    value = group + 0.12 * calls + (0.3 if name.endswith("2") else 0)
                    if name.startswith("clock"):
                        value += 1 + added_ns * calls / 1000
                    cpu[group, name, width] = value
        for width in (256, 1024):
            for change, signal, clock in extra_cost(cpu, pulls, width):
                self.assertAlmostEqual(change, added_ns)
                self.assertAlmostEqual(signal, 0)
                self.assertAlmostEqual(clock, 0)

    def test_fixed_cost_cancels(self):
        self.check_cost(0)

    def test_per_read_cost_survives(self):
        self.check_cost(50)


if __name__ == "__main__":
    main()
