import unittest

from . import report


class Checks(unittest.TestCase):
    def test_require_same_servers_and_different_client(self):
        old = dict(client="a", nginx="n", stock="s")
        report.check_pair(old, dict(old, client="b"))
        for before, after in ((old, dict(nginx="n", stock="s")), (dict(nginx="n", stock="s"), old)):
            with self.assertRaises(ValueError):
                report.check_pair(before, after)
        for bad in (old, dict(old, client="b", stock="other"), dict(client="b", nginx="n")):
            with self.assertRaises(ValueError):
                report.check_pair(old, bad)

    def test_body_identity(self):
        row = dict(body_bytes=1024, body_sha256="785b0751fc2c53dc14a4ce3d800e69ef9ce1009eb327ccf458afe09c242c26c9")
        report.check_size(row)
        for change in (dict(body_bytes=3), dict(body_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                report.check_size(row | change)

    def test_reported_leases(self):
        lines = (report.HERE / "leases.txt").read_text().splitlines()
        predictions = report.predict()
        self.assertEqual(report.check_leases(lines, predictions), 112)
        for line in ("combined watch 4019 1", "stock portable 8115 2"):
            i = next(i for i, text in enumerate(lines) if text.startswith(line + " "))
            for field in (4, 6, 7, 8):
                fields = lines[i].split()
                fields[field] = str(int(fields[field]) - 1)
                altered = lines.copy()
                altered[i] = " ".join(fields)
                with self.assertRaisesRegex(ValueError, "lease disagreement"):
                    report.check_leases(altered, predictions)
        with self.assertRaises(ValueError):
            report.check_leases(lines[:-1], predictions)
