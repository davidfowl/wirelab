"""Keep the scale client alive after its last checked GET until CPU sampling ends."""
from pathlib import Path
import subprocess
import sys
import tempfile


def instrument(source):
    mark = "wall := time.Since(start).Nanoseconds()"
    if source.count(mark) != 1:
        raise ValueError("scale client completion marker changed")
    return source.replace(mark, mark + r"""
	fmt.Println("done")
	_, err = bufio.NewReader(os.Stdin).ReadString('\n')
	must(err)""")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "load.go"
        path.write_text(instrument(Path("bench/scale/main.go").read_text()))
        subprocess.run(["go", "build", "-trimpath", "-o", sys.argv[1], path], check=True)
