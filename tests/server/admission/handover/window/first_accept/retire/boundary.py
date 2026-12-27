"""Compare the actual time veto and two mutations with the Lean rule."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from ...watch.boundary import function, LIB, MS
from .build import change, extend

HERE = Path(__file__).parent


def inputs():
    since = 500 * MS
    for mode in range(3):
        for shift in (-1, 0, 100*MS, 500*MS, 1000*MS):
            moved = since + shift if shift != -1 else 0
            for time in (since, since+600*MS, moved, moved+400*MS):
                for delta in (-1, 0, 1):
                    if time+delta >= since:
                        yield (0, mode, since, moved, time+delta)
        yield (0, mode, since, since-1, since+100*MS)


def lean(samples):
    args = [",".join(map(str, sample)) for sample in samples]
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE/"Protect.lean", *args], text=True)
    return list(map(int, result.splitlines()))


def compare():
    original = preimage.source(preimage.ROOM)
    plain = function(extend(original, False), "protected_wait")
    switched = function(extend(original, True), "protected_wait")
    if plain != switched:
        raise ValueError("different rules")
    arms = {"protected_wait": plain,
            "inclusive": change(plain, "now - moved < 400", "now - moved <= 400"),
            "omit": change(plain, "mode == 2", "mode == 3")}
    source = ["namespace wire", *(s.replace("protected_wait", name) for name, s in arms.items()),
              'test "the later handover lengthens the earlier wait only at the boundary intended" {']
    cases = list(dict.fromkeys(inputs()))
    expected = lean(cases)
    mutations = {name: 0 for name in arms}
    for sample, answer in zip(cases, expected, strict=True):
        _, mode, since, moved, now = sample
        for name in arms:
            altered = (mode == 2 and moved >= since and now >= since + 600*MS and
                       ((name == "inclusive" and now == moved + 400*MS) or
                        (name == "omit" and now < moved + 400*MS)))
            mutations[name] += altered
            value = "true" if bool(answer) != altered else "false"
            source.append(f"    assert {name}({since}, {moved}, {now}, {mode}) == {value}")
    if min(mutations["inclusive"], mutations["omit"]) == 0:
        raise ValueError("missing control")
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        (dest/"package.blood").write_bytes((LIB/"package.blood").read_bytes())
        (dest/"check.blood").write_text("\n".join([*source, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=dest, check=True)
    print(len(cases), "cases", mutations)


if __name__ == "__main__":
    compare()
