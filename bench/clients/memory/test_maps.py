"""Synthetic Linux mapping controls and a local child waiting on stdin."""
from io import BytesIO
import os
import subprocess
import sys
import unittest

from . import maps


def mapping(page=1, name=b"", perms=b"rw-p", rss=4, pss=4, dirty=0):
    return (f"{page:x}000-{page+1:x}000 ".encode() + perms + b" 00000000 00:01 42   " + name +
            f"\nRss: {rss} kB\nPss: {pss} kB\nPss_Dirty: 0 kB\nPrivate_Dirty: {dirty} kB\n"
            "SwapPss: 10 kB\nVmFlags: rd mr\n".encode())


class MapsTests(unittest.TestCase):
    def test_disjoint_and_aliases(self):
        alias = b"/memfd:doublemapper (deleted)"
        data = [
            mapping(1, alias, b"r-xs", pss=2),
            mapping(2, alias, b"rw-s", pss=2),
            mapping(3, b"/runtime/libclrjit.so", b"r-xp", pss=1),
            mapping(4, b"/local/shared/Microsoft.NETCore.App/11.0.1/System.dll"),
            mapping(5, b"/app/lib.so", b"r-xp"),
            mapping(6, b"/app/data with spaces \xff (deleted)"),
            mapping(7, perms=b"rwxp"),
            mapping(8, b"[heap]", dirty=4),
            mapping(9, b"[anon:runtime]", dirty=4),
            mapping(10, b"/memfd:doublemapper-other (deleted)"),
        ]
        result = maps._parse(BytesIO(b"".join(data)))
        self.assertEqual(tuple(result), maps.FIELDS)
        self.assertTrue(all(type(v) is int for v in result.values()))
        self.assertEqual((result["rss_kib"], result["pss_kib"], result["private_dirty_kib"]), (40, 33, 8))
        for bucket, rss, pss in [
                ("jit_exec", 4, 2), ("jit_other", 4, 2), ("runtime_exec", 4, 1),
                ("runtime_other", 4, 4), ("file_exec", 4, 4), ("file_other", 8, 8),
                ("anon_exec", 4, 4), ("anon_other", 8, 8)]:
            self.assertEqual(result[f"{bucket}_rss_kib"], rss)
            self.assertEqual(result[f"{bucket}_pss_kib"], pss)

    def test_incomplete_or_inconsistent(self):
        row = mapping(name=b"/private/example")
        for raw in (b"", row + row, row.split(b"VmFlags")[0], mapping(pss=5), mapping(dirty=5),
                    row.replace(b"Pss: 4 kB\n", b""), row.replace(b"kB", b"B"),
                    row.replace(b"Rss:", b"Rss: 4 kB\nRss:"), row.replace(b"4 kB", b"-1 kB")):
            with self.assertRaises(ValueError) as exc:
                maps._parse(BytesIO(raw))
            self.assertNotIn("private/example", str(exc.exception))

    @unittest.skipUnless(sys.platform == "linux", "Linux procfs required")
    def test_barrier_and_child_ownership(self):
        with self.assertRaises(RuntimeError):
            maps.sample(os.getpid())
        command = [sys.executable, "-B", "-c", "print('ready', flush=True); input()"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            self.assertEqual(child.stdout.readline(), b"ready\n")
            result = maps.sample(child.pid)
            child.communicate(b"\n", timeout=5)
            self.assertEqual(child.returncode, 0)
            with self.assertRaises(RuntimeError):
                maps.sample(child.pid)
        for metric in ("rss_kib", "pss_kib"):
            self.assertGreater(result[metric], 0)
            self.assertEqual(result[metric], sum(result[f"{k}_{metric}"] for k in maps.BUCKETS))


if __name__ == "__main__":
    unittest.main()
