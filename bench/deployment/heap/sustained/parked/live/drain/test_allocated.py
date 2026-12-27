import unittest

from .allocated import ORDER, validate


class Allocated(unittest.TestCase):
    def test_exclude_warmup_and_check_controls(self):
        libs = {"stock": "a" * 64, "split": "b" * 64}
        rows = [dict(arm=a, batch=b, library=libs[a], probe="c"*64, watcher=True, interval=1000,
                     checked=3001, samples=[10, 9010, 10510, 12510], allocated=[1500, 2000]) for b, a in ORDER]
        self.assertEqual(validate(rows, libs), {a: [1.5, 2] * 2 for a in libs})
        for bad in (dict(interval=999), dict(checked=3000), dict(watcher=False), dict(arm="split"),
                    dict(library=libs["split"]), dict(probe="d"*64), dict(allocated=[9000, 1500]),
                    dict(samples=[10, 9010, 10510, 10510], allocated=[1500, 0])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate([rows[0] | bad, *rows[1:]], libs)
        with self.assertRaises(ValueError):
            validate(rows, {"stock": libs["split"], "split": libs["stock"]})
