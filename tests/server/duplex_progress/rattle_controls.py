"""Remove one TCP wakeup at a time. These compatibility builds use rustc."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from .rattle_checks import callback_failure
from .wire import trial

ROOT = Path(__file__).resolve().parents[3] / "src/rattle"
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code"]


def check(binary, direction):
    # The observer serves 500 only when it misses the required outcome.
    # A dead server, an arbitrary timeout or a wrong chunk must fail the run.
    for omitted, name, run in (
        ("Write", "early EOF", lambda: trial(binary, mode="incomplete")),
        ("Read", "writer error", lambda: callback_failure(binary, "writer-error")),
    ):
        expected = direction not in ("Both", omitted)
        try:
            run()
        except AssertionError as error:
            if not expected or error.args != ((b"HTTP/1.1 204 \r\n", b"HTTP/1.1 500 \r\n"),):
                raise
            print(direction, name, "observer missed outcome as expected", flush=True)
        else:
            if expected:
                raise AssertionError(f"{name} missed the absent {omitted} wakeup")
            print(direction, name, "passed", flush=True)


def main():
    if not __debug__:
        raise ValueError("enable response assertions")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        shutil.copytree(ROOT / "src", work / "src")
        path = work / "src/duplex.rs"
        original = path.read_text()
        if original.count("Shutdown::Both") != 1:
            raise ValueError("expected one paired wakeup")
        for direction in ("Both", "Read", "Write"):
            path.write_text(original.replace("Shutdown::Both", "Shutdown::" + direction))
            subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11",
                            "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
            subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib",
                            ROOT / "checks/duplex_progress.rs", "-o", "adapter"], cwd=work, check=True)
            check(work / "adapter", direction)


if __name__ == "__main__":
    main()
