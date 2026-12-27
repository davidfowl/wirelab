"""One fragment. Distinguish returning the lease and remembering the report."""
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).parent


def main():
    for fault, invariant in (("none", None), ("blind", "Remembered"), ("keep", "Released")):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = (HERE / "First.tla").read_text()
            (root / "First.tla").write_text(source)
            config = (HERE / "First.cfg").read_text().replace('"none"', f'"{fault}"')
            (root / "First.cfg").write_text(config)
            result = subprocess.run(["java", "-Xmx96m", "-XX:+UseSerialGC", "-cp", os.environ["TLC_JAR"],
                                     "tlc2.TLC", "-workers", "1", "-seed", "296", "First"],
                                    cwd=root, text=True, capture_output=True, timeout=90)
            if invariant is None:
                ok = result.returncode == 0 and "No error has been found" in result.stdout
            else:
                ok = result.returncode != 0 and f"Invariant {invariant} is violated" in result.stdout
            if not ok:
                raise RuntimeError(result.stdout + result.stderr)
            print(fault, next(line for line in result.stdout.splitlines() if "distinct states found" in line))
            if invariant:
                print(result.stdout.split("Error: The behavior up to this point is:", 1)[1].split("Finished computing", 1)[0].split("states generated", 1)[0].rsplit("\n", 1)[0].strip())


if __name__ == "__main__":
    main()
