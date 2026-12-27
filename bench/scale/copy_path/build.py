"""Add a final handshake after all driver work so we can sample the live client."""
from pathlib import Path
import subprocess
import sys

DRIVER = Path(__file__).resolve().parents[1] / "main.go"


def build(out):
    source = DRIVER.read_text()
    end = 'at(.5), at(.99), dials.Load())\n}\n'
    if not source.endswith(end):
        raise ValueError("scale driver output changed")
    out.mkdir()
    code = out / "main.go"
    code.write_text(source[:-2] + """\tif _, err := bufio.NewReader(os.Stdin).ReadString('\\n'); err != nil {
        panic(err)
    }
}
""")
    subprocess.run(["go", "build", "-trimpath", "-o", out / "client", code], check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
