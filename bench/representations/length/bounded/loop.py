"""Extract one optimized Blood digit loop and check its arithmetic against Decimal.step."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def extract(binary):
    listing = subprocess.check_output(["objdump", "-d", "--no-show-raw-insn", binary], text=True)
    sections = re.split(r"(?m)^[a-f0-9]+ <", listing)
    section, = (s for s in sections if s.startswith("blood$wire_wire.parse_field_"))
    # Pin operands as well as opcodes. The two LEAs preserve the carry flag.
    block = re.compile(r"""^ +(?P<start>[a-f0-9]+): movzbl \(%r12,%rcx,1\),%edx
 +[a-f0-9]+: lea -(?P<offset>0x\w+)\(%rdx\),%esi
 +[a-f0-9]+: cmp \$(?P<threshold>0x\w+),%sil
 +[a-f0-9]+: jb [a-f0-9]+
 +[a-f0-9]+: cmp \$(?P<cutoff>0x\w+),%rax
 +[a-f0-9]+: lea \(%rax,%rax,(?P<scale>\d+)\),%rsi
 +[a-f0-9]+: lea -(?P<zero>0x\w+)\(%rdx,%rsi,(?P<factor>\d+)\),%rdx
 +[a-f0-9]+: cmovb %rdx,%rax
 +[a-f0-9]+: inc %rcx
 +[a-f0-9]+: cmp %rcx,%rbx
 +[a-f0-9]+: jne (?P=start)$""", re.M)
    text = re.sub(r"[ \t]+", " ", re.sub(r" <[^\n]*", "", section))
    match, = block.finditer(text)
    return {k: int(v, 0) for k, v in match.groupdict().items() if k != "start"}


def prove(tmp, constants):
    source = "namespace LoopBytes\n" + "".join(f"def {k} : Nat := {v}\n" for k, v in constants.items())
    (tmp / "LoopBytes.lean").write_text(source + "end LoopBytes\n")
    subprocess.run(["lean", "-o", "LoopBytes.olean", "LoopBytes.lean"], cwd=tmp, check=True)
    return subprocess.run(["lean", "Loop.lean"], cwd=tmp, text=True, capture_output=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    os.environ['LEAN_PATH'] = '.'
    constants = extract(args.binary)
    print(constants, flush=True)
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        for name in ("DecimalBytes", "Decimal"):
            shutil.copy(Path("lean") / (name + ".lean"), tmp)
            subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=tmp, check=True)
        shutil.copy(HERE / "Loop.lean", tmp)
        result = prove(tmp, constants)
        if result.returncode or "sorryAx" in result.stdout or "warning:" in result.stdout:
            raise RuntimeError(result.stdout + result.stderr)
        for theorem in ("digit", "safe", "same", "invariant"):
            if f"'BoundedLoop.{theorem}'" not in result.stdout:
                raise RuntimeError("Missing theorem " + theorem)
        print(result.stdout, end="")
        changed = prove(tmp, dict(constants, cutoff=constants["cutoff"] - 1))
        source = (tmp / "Loop.lean").read_text().splitlines()
        line, = [i for i, s in enumerate(source, start=1) if "have small :" in s]
        if not changed.returncode or f"Loop.lean:{line}:" not in changed.stdout or "error:" not in changed.stdout:
            raise RuntimeError("expected Lean to reject the altered comparison")
        print("Digit range, arithmetic and bound checked. Lean rejected the smaller cutoff.")
