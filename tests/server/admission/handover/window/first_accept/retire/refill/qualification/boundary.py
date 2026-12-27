"""Compare the mode-free helper to Lean, preserving both exact boundary faults."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from ...boundary import inputs, lean, MS
from .production import CANDIDATE, function, probe, ROOT, watcher


def check(source):
    if sha256(source.encode()).hexdigest() != CANDIDATE:
        source = watcher(source)
    rule = function(source, "protected_wait")
    cases = list(dict.fromkeys(sample for sample in inputs() if sample[1] == 2))
    answers = lean(cases)
    code = ["namespace wire", rule,
            probe.change(probe.change(rule, "protected_wait", "inclusive"), "moved < 400", "moved <= 400"),
            probe.change(probe.change(rule, "protected_wait", "omit"),
                         " || now < moved || now - moved < 400000000", ""),
            'test "the production wait matches the handover interval" {']
    changed = [0, 0]
    for (_, _, since, moved, now), ok in zip(cases, answers, strict=True):
        outside = now >= since + 600*MS and moved >= since
        differences = [outside and now == moved + 400*MS, outside and now < moved + 400*MS]
        for i, diff in enumerate(differences):
            changed[i] += diff
        for name, diff in zip(("protected_wait", "inclusive", "omit"), (False, *differences), strict=True):
            code.append(f"    assert {name}({since}, {moved}, {now}) == {str(bool(ok) != diff).lower()}")
    if changed != [2, 9]:
        raise ValueError("missing fault samples")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work/"package.blood").write_bytes((ROOT/"src/blood/package.blood").read_bytes())
        (work/"check.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=work, check=True)
    print(len(cases), "samples, altered answers", changed)


if __name__ == "__main__":
    check(preimage.source(preimage.ROOM))
