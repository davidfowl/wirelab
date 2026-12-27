"""Use the scale client's exact byte checks with a payload valid for prepare_text."""
from pathlib import Path
import subprocess
import sys
import tempfile

from ..build import instrument


def source():
    text = instrument(Path("bench/scale/main.go").read_text())
    target = "want[i] = byte(i)"
    if text.count(target) != 1:
        raise ValueError("scale payload changed")
    return text.replace(target, "want[i] = 'A' + byte(i%26)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "load.go"
        path.write_text(source())
        subprocess.run(["go", "build", "-trimpath", "-o", sys.argv[1], path], check=True)
