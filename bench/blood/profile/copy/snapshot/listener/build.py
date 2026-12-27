"""Build the current boundary Store on the public activation API in isolation."""
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from subprocess import run
from tempfile import TemporaryDirectory
import sys

ROOT = Path(__file__).resolve().parents[6]
STORE = Path("comparison/boundary/blood")


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected one {old!r} in activation shell")
    return source.replace(old, new)


def adapter(store, activation):
    # Keep the exact handler, mutex and destructor. Only swap main's launch path.
    prefix, main = store.split("pub fn main()")
    app = main[main.index("        let items:"):main.index("        // PORT WORKERS CONNECTIONS.")].rstrip()
    _, shell = activation.split("pub fn main()")
    shell = replace_once(shell, 'args.len() != 2 || (args[1] != "A" && args[1] != "B")', "args.len() != 1")
    shell = replace_once(shell, '        let app = Instance { label: if args[1] == "A" { 65 } else { 66 } }', app)
    shell = replace_once(shell, "port: 0, backlog: 0, workers: 1", "port: 0, backlog: 0")
    return prefix + "pub fn main()" + shell


def build(binary):
    with TemporaryDirectory(dir=binary.parent) as tmp:
        work = Path(tmp)
        digest = sha256()
        for directory in (Path("src/blood"), STORE):
            (work / directory).mkdir(parents=True)
            for source in sorted((ROOT / directory).glob("*.blood")):
                path = source.relative_to(ROOT)
                copyfile(source, work / path)
                digest.update(str(path).encode() + b"\0" + source.read_bytes() + b"\0")
        path = work / STORE / "main.blood"
        path.write_text(adapter(path.read_text(), (ROOT / "tests/library/activation/blood/main.blood").read_text()))
        print("input", digest.hexdigest(), "adapter", sha256(path.read_bytes()).hexdigest(), flush=True)
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "comparison/boundary/blood"] }\n')
        run(["blood", "build", "-o", str(binary)], cwd=work / STORE, check=True)
        print("binary", sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
