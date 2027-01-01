"""Check that the Early Hints test rejects a Rattle library with one rule removed.

Each altered build must fail tests/library/early_hints.py with the named reason.
The builds use rustc, so these runs carry no native verdict."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import early_hints
from tests.library.handlers import APPS

RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
STEPS = [[*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"],
         [*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"]]
LIBRARY = "src/lib.rs"
CHANGES = [
    ("send hints to HTTP/1.0", "                    if !h.legacy {", "                    if true {",
     "a 103 reached an HTTP/1.0 client"),
    ("do not count a hint dropped for HTTP/1.0", "if tunnel || left == 0 {",
     "if h.legacy { left = left.max(2); }\n                    if tunnel || left == 0 {",
     "HTTP/1.0 first status expected b'HTTP/1.1 500 Internal Server Error', got b'HTTP/1.1 200 OK'"),
    ("write a hint value without checking it", '            Self::append_field(wire, "Link", value, 0)?;',
     '            wire.extend_from_slice(b"Link: ");\n            wire.extend_from_slice(value);\n'
     '            wire.extend_from_slice(b"\\r\\n");',
     "final failure expected b'HTTP/1.1 500 Internal Server Error', got b'HTTP/1.1 103 Early Hints'"),
    ("accept any field name in a hint", '!name.eq_ignore_ascii_case("link") || ', "",
     "final failure expected b'HTTP/1.1 500 Internal Server Error', got b'HTTP/1.1 103 Early Hints'"),
    ("remove the limit on hints", "let mut left = self.options.max_interim - granted as usize;",
     "let mut left = usize::MAX - granted as usize;",
     "final failure expected b'HTTP/1.1 500 Internal Server Error', got b'HTTP/1.1 103 Early Hints'"),
    ("give the final response a new clock", "            Some(budget) => Output::with(socket, budget, None),",
     "            Some(_) => Output::new(socket, self.options.write_timeout),",
     "no body after the shared budget ran out expected b'', got b'x'"),
]


def run(work):
    for step in STEPS:
        done = subprocess.run(step, cwd=work, text=True, capture_output=True, timeout=300)
        if done.returncode:
            raise RuntimeError(done.stdout[-2000:] + done.stderr[-2000:])
    original = APPS["rust"]
    APPS["rust"] = [str(work / "handler")], original[1]
    try:
        early_hints.run("rust")
    except (AssertionError, ValueError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        APPS["rust"] = original


for change, old, new, reason in [("nothing", None, None, None), *CHANGES]:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "rattle"
        for part in ("src", "checks"):
            shutil.copytree(ROOT / "src/rattle" / part, work / part)
        if old:
            text = (work / LIBRARY).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (work / LIBRARY).write_text(text.replace(old, new))
        with open(os.devnull, "w") as quiet:
            saved, sys.stdout = sys.stdout, quiet
            try:
                error = run(work)
            finally:
                sys.stdout = saved
        if not old:
            assert error is None, f"unaltered build: {error}"
            print("unaltered rustc build passed", flush=True)
            continue
        assert error and reason in error, f"{change}: {error}"
        print(f"caught {change}: {error[:150]}", flush=True)
