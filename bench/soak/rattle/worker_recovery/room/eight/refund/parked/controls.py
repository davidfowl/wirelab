"""Test what the single-worker schedule catches in disposable rustc builds."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from .capture import HERE, check, expected, trial

ROOT = HERE.parents[7] / "src/rattle"
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code"]
KEEP = "reservation.keep();"
REFUND = "self.available.fetch_add(self.bytes, Ordering::Relaxed);"
RESUME = "if held { return Some(Reservation::resume(available, bytes)); }"
CHANGES = {
    "ordinary": (KEEP, KEEP),
    "early": (KEEP, "drop(reservation);"),
    "lost": (REFUND, "self.available.fetch_add(0, Ordering::Relaxed);"),
    # Wrong even though the sole worker cannot run /free inside this gap.
    "transient": (RESUME, """if held {
            available.fetch_add(bytes, Ordering::Relaxed);
            return Reservation::take(available, bytes);
        }"""),
}


def build(work, name):
    shutil.copytree(ROOT / "src", work / "src")
    source = work / "src/lib.rs"
    text = source.read_text()
    old, new = CHANGES[name]
    if text.count(old) != 1:
        raise ValueError(f"changed reservation site for {name}")
    source.write_text(text.replace(old, new))
    subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11",
                    "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
    subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib",
                    ROOT / "checks/soak.rs", "-o", "adapter"], cwd=work, check=True)
    return work / "adapter"


def control(name):
    with tempfile.TemporaryDirectory() as temp:
        binary = build(Path(temp), name)
        row = None
        try:
            row = trial([str(binary)], 1, "fixed")
            check(row)
        except ValueError as error:
            if name == "early" and str(error) == "status expected b'HTTP/1.1 503 ', got b'HTTP/1.1 100 '":
                print(name, "refusal replaced by Continue")
                return
            if (name == "lost" and row and str(error).startswith("credit expected ")
                    and row["free"] == expected("fixed")[:5] + [0, 0]):
                print(name, "both returns missing")
                return
            raise
        if name not in ("ordinary", "transient"):
            raise ValueError(f"missed {name}")
        print(name, row["free"])


if __name__ == "__main__":
    for change in CHANGES:
        control(change)
