"""Check that the duplex test rejects a Rattle library with one rule removed.

Each altered build must fail tests/library/duplex.py with the named reason.
The first one ignores whether the upload was read to its end. It must still
pass every case with a complete upload, which is why those cases alone are
not enough. The builds use rustc, so these runs carry no native verdict.
Pass the names of some changes to run only those."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import duplex
from tests.library.handlers import APPS

RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
STEPS = [[*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"],
         [*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"]]
LIBRARY = "src/lib.rs"
REFUSAL = "expected b'HTTP/1.1 500 Internal Server Error', got b'HTTP/1.1 200 OK'"
START = "        duplex.commit(&envelope.head, None)?;\n        let produced = produce(&mut duplex);\n"
CHANGES = [
    ("finish without the whole upload", LIBRARY,
     "duplex_end(duplex.input.ended(), !", "duplex_end(true, !",
     "producer stopped reading a fixed upload: EOF with no last chunk and no successor expected b'', got b'0\\r\\n\\r\\n"),
    ("finish after the producer failed", LIBRARY,
     "let produced = produced.is_ok() && !worker", "let produced = !worker",
     "producer failed after a fixed upload: EOF with no last chunk and no successor expected b'', got b'0\\r\\n\\r\\n"),
    ("accept a write after a failed read", LIBRARY,
     "        if self.input.broken() { return Err(io::ErrorKind::BrokenPipe.into()); }\n", "",
     "fixed upload cut short: EOF with no late record, last chunk or second status expected b'', got b'4\\r\\nlate\\r\\n"),
    ("serve the next request after an incomplete reply", LIBRARY,
     "                        exchange.outcome = failure;\n                        return None;\n"
     "                    }\n                    exchange.outcome = ExchangeOutcome::Completed;\n"
     "                    if close { break; }\n                    continue;",
     "                        exchange.outcome = failure;\n                        continue;\n"
     "                    }\n                    exchange.outcome = ExchangeOutcome::Completed;\n"
     "                    if close { break; }\n                    continue;",
     "producer stopped reading a fixed upload: EOF with no last chunk and no successor expected b'', got b'HTTP/1.1 "),
    ("close after every complete reply", LIBRARY,
     "                    if close { break; }\n                    continue;", "                    break;",
     "each record acknowledged, head before upload, reuse: expected CRLF line, got b''"),
    ("run the producer before sending the head", LIBRARY, START,
     "        let produced = produce(&mut duplex);\n        duplex.commit(&envelope.head, None)?;\n",
     "each record acknowledged, head before upload, reuse: timed out"),
    ("leave the head in the transport buffer", LIBRARY,
     "output.write_all(bytes).and_then(|_| output.flush()).map_err(|_| {", "output.write_all(bytes).map_err(|_| {",
     "rust hosted: fixed upload, each record acknowledged, head before upload, reuse: timed out"),
    ("leave a record in the transport buffer", LIBRARY,
     "            result = body.output.flush();\n", "",
     "rust hosted: fixed upload, each record acknowledged, head before upload, reuse: timed out"),
    ("let a read outlast the write deadline", "src/phase.rs",
     "        if earlier { self.budget = write; }", "        if false { self.budget = write; }",
     "rust write: stalled upload at the write deadline: timed out"),
    ("let a write outlast the body deadline", "src/phase.rs",
     "        if earlier { self.budget = write; }\n        (self.budget.clone(), earlier)",
     "        if earlier { self.budget = write.clone(); }\n        (write, earlier)",
     "rust body: unread reply at the body deadline: the server was still open after"),
    ("earn time after the transfer", "src/request_body.rs",
     "        self.cursor.frozen = true;\n", "", "rust body: no time earned after the transfer: closed late"),
    ("forget the time earned before the transfer", "src/request_body.rs",
     "if steps != 0 && !self.frozen {", "if false {", "rust body: time earned before the transfer: closed after 0."),
    ("accept a duplex reply to HEAD", LIBRARY,
     "if !buffer && !head_only && !tunnel {", "if !buffer && !tunnel {", "HEAD " + REFUSAL),
    ("accept a duplex reply from a buffered handler", LIBRARY,
     "if !buffer && !head_only && !tunnel {", "if !head_only && !tunnel {",
     "duplex from a buffered handler " + REFUSAL),
    ("accept a duplex reply after a hint", LIBRARY,
     "\n            if response.needs_upload() {", "\n            if response.needs_upload() && hinted.is_none() {", "duplex after a hint " + REFUSAL),
    ("send chunks to HTTP/1.0", LIBRARY,
     "self.duplex(&mut input, produce, &envelope, !h.legacy, worker, &handed)",
     "self.duplex(&mut input, produce, &envelope, true, worker, &handed)",
     "HTTP/1.0 content expected b'aend:0', got b'1\\r\\na\\r\\n"),
]


def run(work, only=None):
    for step in STEPS:
        done = subprocess.run(step, cwd=work, text=True, capture_output=True, timeout=600)
        if done.returncode:
            raise RuntimeError(done.stdout[-2000:] + done.stderr[-2000:])
    original = APPS["rust"]
    APPS["rust"] = [str(work / "handler")], original[1]
    duplex.HOST_STDERR = subprocess.DEVNULL
    try:
        duplex.run("rust", only, report=lambda *_, **__: None)
    except (AssertionError, ValueError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        APPS["rust"] = original


wanted = sys.argv[1:] or [entry[0] for entry in CHANGES]
if unknown := set(wanted) - {entry[0] for entry in CHANGES}:
    sys.exit(f"unknown changes: {unknown}")
for change, file, old, new, reason in [("nothing", LIBRARY, None, None, None), *(e for e in CHANGES if e[0] in wanted)]:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "rattle"
        for part in ("src", "checks"):
            shutil.copytree(ROOT / "src/rattle" / part, work / part)
        if old:
            text = (work / file).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (work / file).write_text(text.replace(old, new))
        error = run(work)
        complete = run(work, duplex.COMPLETE_UPLOADS) if change == CHANGES[0][0] else None
        if not old:
            assert error is None, f"unaltered build: {error}"
            print("unaltered rustc build passed", flush=True)
            continue
        assert error and reason in error, f"{change}: {error}"
        print(f"caught {change}: {error[:170]}", flush=True)
        if change == CHANGES[0][0]:
            assert complete is None, f"{change}: {complete}"
            print("  the same build passed every case with a complete upload", flush=True)
