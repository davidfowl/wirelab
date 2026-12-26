"""Exercise source substitutions and project settings without starting a client."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import build


PROGRAM = (build.ROOT / "bench/clients/csharp/Program.cs").read_text()
SRC = build.ROOT / "src/csharp"


class BuildTests(unittest.TestCase):
    def test_original_requests_and_reply_checks(self):
        result = build.inject(PROGRAM)
        start = PROGRAM.index("int size =")
        ready = PROGRAM.index('Console.WriteLine("ready")')
        self.assertIn(PROGRAM[start:ready] + 'Probe.Pause("warm");\nawait run(count);\nProbe.Finish(run);', result)
        self.assertTrue(result.endswith(PROGRAM[PROGRAM.index("void Check("):]))
        setup = result[:result.index("int size =")]
        self.assertIn('Probe.Pause("start");\nif (kind == "empty")', setup)
        self.assertIn('Probe.Pause("warm");\n    Probe.Finish(null);\n    return;', setup)

    def test_missing_or_duplicate_checkpoints(self):
        for marker in ("int size = name switch", 'Console.WriteLine("ready");\nConsole.ReadLine();',
                       'Console.WriteLine("done");\nConsole.ReadLine();'):
            for copies in (0, 2):
                with self.subTest(marker=marker, copies=copies), self.assertRaises(ValueError):
                    build.inject(PROGRAM.replace(marker, marker * copies))

    def test_source_variants(self):
        original = {name: (SRC / name).read_text().replace(new, old)
                    for name, _, old, new in build.sites()}
        with TemporaryDirectory() as tmp:
            src = Path(tmp)
            for variant in ("before", "defaults", "fields", "both"):
                with self.subTest(variant=variant):
                    for name, text in original.items():
                        (src / name).write_text(text)
                    build.configure(src, variant)
                    wire = (src / "Wire.cs").read_text()
                    server = (src / "Server.cs").read_text()
                    if variant in ("defaults", "both"):
                        self.assertEqual(wire.count("ClientDefaults"), 2)
                        wire = wire.replace("    private static readonly Http11.ServerOptions ClientDefaults = new();\n", "")
                        wire = wire.replace("this(transport, token, ClientDefaults,", "this(transport, token, new(),")
                    if variant in ("fields", "both"):
                        line = '        12 when Ascii.EqualsIgnoreCase(name, "content-type"u8) => "content-type",\n'
                        self.assertEqual(server.count(line), 1)
                        server = server.replace(line, "")
                    self.assertEqual(wire, original["Wire.cs"])
                    self.assertEqual(server, original["Server.cs"])
                    build.configure(src, "before")
                    for name, text in original.items():
                        self.assertEqual((src / name).read_text(), text)
            with self.assertRaises(ValueError):
                build.configure(src, "unknown")

    def test_missing_or_duplicate_library_sites(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp)
            for variant, file in (("defaults", "Wire.cs"), ("fields", "Server.cs")):
                for copies in (0, 2):
                    for name, *_ in build.sites():
                        (src / name).write_text((SRC / name).read_text() * (copies if name == file else 1))
                    with self.subTest(variant=variant, copies=copies), self.assertRaises(ValueError):
                        build.configure(src, variant)

    def test_plain_and_instrumented_gc_modes(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            config = output / "Clients.runtimeconfig.json"
            for plain in (False, True):
                for workstation in (False, True):
                    def inspect(cmd, *, cwd, check):
                        self.assertTrue(check)
                        self.assertEqual("-p:ServerGarbageCollection=false" in cmd, workstation)
                        project = cwd / "bench/clients/csharp"
                        self.assertEqual((project / "Probe.cs").exists(), not plain)
                        self.assertEqual((project / "Program.cs").read_text(), PROGRAM if plain else build.inject(PROGRAM))

                    with self.subTest(plain=plain, workstation=workstation), patch.object(build.subprocess, "run", inspect):
                        for server in (False, True):
                            props = {"System.GC.Server": server}
                            config.write_text(json.dumps({"runtimeOptions": {"configProperties": props}}))
                            if server == workstation:
                                with self.assertRaisesRegex(ValueError, "GC mode"):
                                    build.build(output, plain=plain, workstation=workstation)
                            else:
                                build.build(output, plain=plain, workstation=workstation)
