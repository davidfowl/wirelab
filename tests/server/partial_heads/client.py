"""Use the scale client with the public example's exact response body."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..slow_replies.dispatch.build import ROOT, edit


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        source = Path(folder) / "main.go"
        source.write_bytes((ROOT / "bench/scale/main.go").read_bytes())
        edit(source, ('''\twant := make([]byte, size)
\tfor i := range want {
\t\twant[i] = byte(i)
\t}''', '''\twant := []byte("Hello World!")
\tif len(want) != size {
\t\tpanic("wrong example size")
\t}'''))
        subprocess.run(["go", "build", "-o", sys.argv[1], source], check=True)
