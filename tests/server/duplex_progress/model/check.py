"""Check the upload and response schedules and validate TLC's counterexamples."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
JAR_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def run(jar, model, config, label, expected, witness):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / f"{model}.tla").write_bytes((HERE / f"{model}.tla").read_bytes())
        (root / f"{model}.cfg").write_text(config)
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={root}", "-cp", jar, "tlc2.TLC", "-workers", "1",
             "-seed", "1", model],
            cwd=root, text=True, timeout=90, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    output = result.stdout
    if (result.returncode == 0) != (expected is None) or (expected or "No error has been found") not in output:
        raise RuntimeError(output)
    if expected:
        final = output.rsplit("State ", 1)[-1]
        state = dict(re.findall(r'(\w+) = "?(\w+)', final))
        if not witness(state):
            raise RuntimeError("Unexpected counterexample\n" + final)
    stats = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(f"{label}: {expected or 'passed'}. {stats}", flush=True)


def check(jar, mode, up=1, down=1, expected=None, witness=None):
    config = (HERE / "Overlap.cfg").read_text().replace('"duplex"', f'"{mode}"')
    config = config.replace("Up = 1", f"Up = {up}").replace("Down = 1", f"Down = {down}")

    def counters(state):
        return witness(*(int(state[name]) for name in ("sent", "drained", "written", "received")))

    run(jar, "Overlap", config, f"{mode} up={up} down={down}", expected, counters)


def lease(jar, mode, expected=None):
    config = (HERE / "Lease.cfg").read_text().replace('"cancel"', f'"{mode}"')

    def blocked(state):
        return (state["eof"] == state["held"] == "TRUE" and state["reading"] == "FALSE"
                and state["signalled"] == ("FALSE" if mode == "noCancel" else "TRUE")
                and state["rejected"] == ("TRUE" if mode == "early" else "FALSE"))

    run(jar, "Lease", config, f"lease {mode}", expected, blocked)


def join(jar, mode, invariant=None):
    config = (HERE / "Join.cfg").read_text().replace('"join"', f'"{mode}"')
    expected = f"Invariant {invariant} is violated" if invariant else None

    def witness(state):
        if mode == "early":
            return state["writer"] == "running"
        if mode == "forget":
            return state["first"] != "none" and state["verdict"] == "end"
        return (state["reader"] == state["writer"] == "failed"
                and {state["first"], state["verdict"]} == {"read", "write"})

    run(jar, "Join", config, f"join {mode}", expected, witness)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path, nargs="?", default=HERE.parents[4] / "scratch/tla2tools.jar")
    jar = parser.parse_args().jar.resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != JAR_SHA256:
        raise ValueError("Use the TLC jar pinned by scripts/setup-toolchains.sh")

    check(jar, "duplex")
    check(jar, "readFirst", expected="Deadlock reached",
          witness=lambda *counts: counts == (0, 0, 0, 0))
    check(jar, "writeFirst", expected="Deadlock reached",
          witness=lambda *counts: counts == (1, 0, 2, 1))
    check(jar, "writeFirst", up=3)
    check(jar, "writeFirst", down=2)
    check(jar, "early", expected="Invariant Boundary is violated",
          witness=lambda sent, drained, written, received: drained < 3 and written == 4)

    join(jar, "join")
    join(jar, "early", "Ownership")
    join(jar, "forget", "Completion")
    join(jar, "overwrite", "Cause")

    lease(jar, "cancel")
    lease(jar, "noCancel", "Deadlock reached")
    lease(jar, "stuck", "Deadlock reached")
    lease(jar, "early", "Invariant Ownership is violated")


if __name__ == "__main__":
    main()
