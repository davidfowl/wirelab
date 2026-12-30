"""Use real shutdown on either side of a controlled body refill in native Rattle."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from evidence.rattle_probe import ROOT, build, prepare, replace

HERE = Path(__file__).resolve().parent


def instrument(work, base, mutant):
    prepare(work, base)
    (work / "checks").mkdir()
    shutil.copyfile(HERE / "cancel_reads.rs", work / "checks/handler.rs")
    shutil.copyfile(HERE / "cancel_gate.rs", work / "src/cancel_gate.rs")
    # Borrow the gate for the same lifetime as the normal cancellation flag.
    shutdown = work / "src/shutdown.rs"
    code = replace(shutdown.read_text(), "struct Shared {", "struct Shared { gate: crate::Gate,")
    code = replace(code, "Arc::new(Shared {", "Arc::new(Shared { gate: crate::Gate::new(),")
    code = replace(code, "impl ShutdownHandle {", """impl ShutdownHandle {
    pub fn gate(&self) -> &crate::Gate { &self.shared.gate }""")
    shutdown.write_text(replace(code, "impl Worker<'_> {", """impl Worker<'_> {
    pub(super) fn gate(&self) -> &crate::Gate { self.control.gate() }"""))
    library = work / "src/lib.rs"
    code = replace(library.read_text(), "payload.cancellation =", """payload.gate = worker.map(|slot| slot.gate());
            payload.cancellation =""")
    library.write_text(code + "\nmod cancel_gate;\npub use cancel_gate::Gate;\n")
    phase = work / "src/phase.rs"
    code = replace(phase.read_text(), "pub(super) cancellation:", """pub(super) gate: Option<&'a crate::Gate>,
    pub(super) cancellation:""")
    code = replace(code, "cancellation: None", "gate: None, cancellation: None")
    code = replace(code, "match self.input(read) {", """let result = self.input(read);
            if matches!(result, Ok(n) if n > 0) && let Some(gate) = self.gate {
                gate.completed(self.reader.buffer());
            }
            match result {""")
    if mutant:
        code = replace(code, "self.cancellation.is_some_and(|flag| flag.load(ORDER))", "false")
    phase.write_text(code)


def check(lines, mutant):
    expected = []
    for kind, prefix in (("fixed", 3), ("trailer", 4), ("buffer", 0)):
        for expired in (0, 1):
            started = kind != "buffer" or not expired
            delivered = not expired or (mutant and started)
            trailers = kind == "trailer" and delivered
            expected.append(f"{kind},{expired},{prefix},{int(delivered)},{int(trailers)},{int(started)},0")
    if lines != expected:
        raise ValueError(f"expected {expected}, got {lines}")


def run_pair(base, graph):
    for mutant in (False, True):
        print("Omit cancellation sample:", mutant, flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            work = Path(tmp)
            instrument(work, base, mutant)
            binary = build(work, graph)
            result = subprocess.check_output(
                ["python3", "-B", ROOT / "tools/netns.py", binary], text=True, timeout=60)
            print(result, end="")
            check(result.splitlines(), mutant)
