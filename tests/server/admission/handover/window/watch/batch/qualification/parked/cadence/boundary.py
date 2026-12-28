"""Compare native following_scan with the independently evaluated Lean rule."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from .....boundary import function
from ....build import patch, probe, ROOT
from .build import candidate


def compare():
    lib = ROOT / "src/blood"
    original = patch(preimage.source(preimage.ROOM), wide=True)
    rule = function(candidate(original), "following_scan")
    fixed = function(candidate(original, measured=True), "following_scan")
    idle = preimage.source(preimage.IDLE)
    constants = [line for line in idle.splitlines()
                 if line.startswith(("priv const CROWD_INTERVAL_NS:", "priv const GRACE_NS:"))]
    stamps = sorted({0, 1, *(n + delta for n in (50_000_000, 100_000_000, 1_000_000_000,
                                                  2**64 - 150_000_002) for delta in (-1, 0, 1))})
    command = ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Scan.lean")]
    answers = subprocess.check_output([*command, *map(str, stamps)], text=True).splitlines()
    source = ["namespace wire", *constants, rule,
              probe.change(fixed, "following_scan", "measured"),
              rule.replace("following_scan", "short_poll").replace("CROWD_INTERVAL_NS", "SHORT_NS"),
              rule.replace("following_scan", "equal_poll").replace("CROWD_INTERVAL_NS", "GRACE_NS"),
              "priv const SHORT_NS: u64 = 10000000",
              probe.change(probe.change(rule, "following_scan", "late"), " - GRACE_NS", ""),
              probe.change(probe.change(rule, "following_scan", "early"), "(CROWD_INTERVAL_NS - GRACE_NS)", "0"),
              'test "next observation and both timing controls" {']
    for stamp, line in zip(stamps, answers, strict=True):
        expected, interval, grace = map(int, line.split())
        source += [f"    assert CROWD_INTERVAL_NS == {interval}",
                   f"    assert GRACE_NS == {grace}",
                   f"    assert following_scan({stamp}) == {expected}",
                   f"    assert measured({stamp}) == {expected}",
                   f"    assert short_poll({stamp}) == {stamp + 10_000_000}",
                   f"    assert equal_poll({stamp}) == {stamp + grace}",
                   f"    assert early({stamp}) < {expected}",
                   f"    assert late({stamp}) > {expected}"]
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        (dest / "package.blood").write_bytes((lib / "package.blood").read_bytes())
        (dest / "check.blood").write_text("\n".join([*source, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=dest, check=True)
    print(len(stamps), "clock samples")


if __name__ == "__main__":
    compare()
