"""Check that the idle pressure schedule catches excess retirements in C#."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bench.connection_ceiling import idle

HOST = Path("bench/connection_ceiling/csharp")
SLOTS = 512
# One active upload leaves 511 eligible peers. With a cap of 64 the old
# one-eighth rule takes effect and retires 63 peers in one scan.
EXPECTED = f"{(SLOTS - 1) // 8} retired for one waiter, limit 32"


def check(altered):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for part in (Path("src/csharp"), HOST):
            shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copy(ROOT / "global.json", root)
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, root)
        if altered:
            source = root / "src/csharp/IdleSlots.cs"
            text = source.read_text()
            old = "const int MaxBatch = 32;"
            assert text.count(old) == 1, "MaxBatch declaration moved"
            source.write_text(text.replace(old, "const int MaxBatch = 64;"))

        build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                               cwd=root / HOST, text=True, capture_output=True, timeout=300)
        if build.returncode:
            raise RuntimeError(build.stdout + build.stderr)
        command = idle.SERVERS["C#"]
        probe = root / Path(command[-1]).relative_to(ROOT)
        assert probe.is_file() and probe != Path(command[-1]), "expected a freshly built probe"
        idle.SERVERS["C#"] = [*command[:-1], str(probe)]
        try:
            result = idle.measure(SLOTS)
        except AssertionError as error:
            if not altered or str(error) != EXPECTED:
                raise
            print(f"C# caught MaxBatch = 64: {error}")
        else:
            assert not altered, "MaxBatch = 64 escaped the idle retirement check"
            print(f"C# original passed with {result['many_idle_retired']} retired for one waiter", flush=True)
        finally:
            idle.SERVERS["C#"] = command


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    check(altered=False)
    check(altered=True)
