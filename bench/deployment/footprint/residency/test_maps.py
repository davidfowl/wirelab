import unittest
from unittest.mock import patch

from .maps import snapshot, validate


SMAPS = """1000-3000 r-xp 0 00:01 1 /bin/{image}
Pss: 7 kB
3000-4000 r--p 0 00:01 2 /bin/Probe.so
Pss: 3 kB
4000-5000 rw-p 0 00:00 0 [heap]
Pss: 2 kB
5000-6000 rw-p 0 00:00 0 [stack]
Pss: 1 kB
4000000-4001000 rw-p 0 00:00 0
Pss: 4 kB
4001000-8000000 ---p 0 00:00 0
Pss: 0 kB
"""


def sample(text):
    with patch("pathlib.Path.read_text", return_value=text) as read:
        result = snapshot(123)
        read.assert_called_once()
        return result


class ResidencyTests(unittest.TestCase):
    def test_both_hosts(self):
        for name in ("Store", "Probe", "Probe (deleted)"):
            with self.subTest(name=name):
                self.assertEqual(sample(SMAPS.format(image=name)),
                                 dict(mainHeap=2, arenaShape=4, image=7, files=3,
                                      other=1, total=17, arenaMaps=2))

    def test_special_mappings(self):
        text = SMAPS.format(image="Store")
        for name in ("libclrjit.so", "dotnet", "Library.dll"):
            self.assertEqual(sample(text.replace("Probe.so", name))["files"], 3)
        data = sample(text.replace("/bin/Probe.so", "/memfd:doublemapper (deleted)"))
        self.assertEqual((data["files"], data["other"]), (0, 4))

    def test_shape_requires_matching_reservation(self):
        data = sample(SMAPS.format(image="Store").replace("8000000", "8001000"))
        self.assertEqual((data["arenaMaps"], data["arenaShape"], data["other"]), (1, 0, 5))

    def test_bad_maps(self):
        text = SMAPS.format(image="Probe")
        for bad in (text.replace("Probe\n", "Probe2\n"), text.replace("7 kB", "9 kB"),
                    text.replace("3 kB", "3 B"), text.replace("Pss: 4 kB", "")):
            with self.assertRaises(ValueError):
                sample(bad)

    def test_bad_archive(self):
        data = sample(SMAPS.format(image="Store"))
        for change in (dict(total=16), dict(other=True), dict(files=-1, total=13),
                       dict(arenaMaps=1), dict(extra=0)):
            with self.assertRaises(ValueError):
                validate(data | change)
        del data["files"]
        with self.assertRaises(ValueError):
            validate(data)
