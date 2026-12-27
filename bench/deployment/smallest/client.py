"""Build the scale client so that it keeps every connection open until it reads a byte.

Usage: python -m bench.deployment.smallest.client OUTPUT
"""
from pathlib import Path
import subprocess
import sys
import tempfile

CHANGES = (
    ('dials.Load())\n}', '''dials.Load())
	_, err = bufio.NewReader(os.Stdin).ReadByte()
	must(err)
	// Without this, Go may collect the connections while we wait, which closes them.
	runtime.KeepAlive(idle)
}'''),
    ('\t"os"\n', '\t"os"\n\t"runtime"\n'),
)


def source():
    text = (Path(__file__).parents[2] / "scale/main.go").read_text()
    for before, after in CHANGES:
        assert text.count(before) == 1, "review the scale client"
        text = text.replace(before, after)
    return text


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "main.go"
        path.write_text(source())
        subprocess.run(["go", "build", "-o", sys.argv[1], path], check=True)
