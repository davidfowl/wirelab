"""Sample native reservation, publication, return and take_job code."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from tests.server.admission.handover.window.watch.boundary import function
from .build import materialize, probe

HERE = Path(__file__).parent
change = probe.change


def fixture(work):
    materialize(work)
    lib = work / "src/blood"
    source = preimage.source(preimage.ROOM)
    offer = change(function(source, "offer_inline"), "offer_inline(listener: Acceptor, peer: std.os.Fd)",
                   "scripted(listener: Acceptor, signal: u64, drift: i64, fault: u64)")
    offer = change(offer, " needs { std.sys.Poll }", "")
    offer = change(offer, "sample(peer)", "pulse(listener, signal, drift)")
    offer = change(offer, "free <= 0", "(free <= 0 && fault != 1)")
    offer = change(offer, "    let (_, won)", """    if fault == 2 {
        let _ = listener.room.free.fetch_sub(1, .SeqCst)
        return true
    }
    let (_, won)""")
    start = source.index("            match (listener.room.ready.try_send(.Serve(move guest)))")
    send = source[start:source.index("\n            continue", start)]
    # Omit the failed-job refund in one altered helper.
    restore = function(source, "return_inline")
    bad = change(restore, "return_inline", "no_refund")
    bad = change(bad, "    let _ = listener.room.free.fetch_add(1, .SeqCst)\n", "")
    code = (HERE / "offer.blood").read_text().removeprefix("namespace wire")
    code = change(code, "OFFER", offer + "\n" + bad)
    code = change(code, "PUBLISH", "        if fault == 3 {\n" + send.replace("return_inline", "no_refund")
                  + "\n        } else {\n" + send + "\n        }")
    with (lib / "shutdown.blood").open("a") as f:
        f.write(code)
    (lib / "main.blood").write_text("namespace wire\n")
    return lib


def compare():
    lean = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Offer.lean"]).splitlines()
    with TemporaryDirectory() as tmp:
        lib = fixture(Path(tmp))
        subprocess.run(["blood", "build", "-o", "offer"], cwd=lib, check=True)
        native = subprocess.check_output([lib / "offer"], timeout=20).splitlines()
    if len(lean) != 90 or len(native) != 4 * len(lean) or native[:90] != lean:
        raise ValueError("native and Lean differ")
    for index, (fault, expected) in enumerate((("no waiter", 28), ("stale credit", 12), ("missing refund", 3)), 1):
        altered = native[90 * index:90 * (index + 1)]
        missed = sum(a != b for a, b in zip(lean, altered, strict=True))
        if missed != expected:
            raise ValueError(f"{fault} changed {missed} samples instead of {expected}")
        print(fault, missed, "differences of 90")


if __name__ == "__main__":
    compare()
