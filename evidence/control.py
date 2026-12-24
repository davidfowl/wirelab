"""Verify the original, then require the intended theorem to fail on a changed copy."""
import pathlib, subprocess, tempfile, re


def verify(path):
    return subprocess.run(["lean",str(path)],stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,text=True,timeout=45)

def check(module, mutations):
    source = pathlib.Path(f"lean/{module}.lean").read_text()
    original = verify(f"lean/{module}.lean")
    print(original.stdout,end='')
    original.check_returncode()
    if 'sorryAx' in original.stdout:
        raise SystemExit('admitted proof')
    for before, after, theorem in mutations:
        if source.count(before) != 1:
            raise ValueError(before)
        mutant = source.replace(before,after)
        line = mutant[:mutant.index('theorem '+theorem)].count('\n')+1
        stop = mutant.index('\n\n',mutant.index('theorem '+theorem))
        end = mutant[:stop].count('\n')+1
        with tempfile.TemporaryDirectory(dir='../scratch') as d:
            path = pathlib.Path(d)/f'{module}.lean'
            path.write_text(mutant)
            result = verify(path)
            errors = re.findall(rf'{module}\.lean:(\d+):\d+: error: (.*)',result.stdout)
            if result.returncode != 1 or not errors or not line <= int(errors[0][0]) <= end:
                raise RuntimeError(result.stdout)
            if not re.search('unsolved goals|tactic|type mismatch|omega could not prove', errors[0][1],re.I):
                raise RuntimeError(result.stdout)
            print(f"Negative control: {theorem} rejected {after}")

check("Ingress", [
    ("| .reading _, .framingError => .failed","| .reading _, .framingError => .settled","drainError"),
    ("if n ≤ left then .reading (left-n)", "if n ≤ left then .reading left", "account"),
    ("if n ≤ left then .reading (left-n)", "if n < left then .reading (left-n)", "account"),
])
check("Authority", [
    ("| _,.absolute a => some a", "| _,.absolute a => some h", "absoluteWins"),
    ("| .options,.star => some h", "| _,.star => some h", "starIff"),
    ("| .host (some _) => .host (some a)", "| .host (some h) => .host (some h)", "projectedHosts"),
])
check("Sections", [
    ("decide (2 ≤ q.bytes)", "decide (1 ≤ q.bytes)", "exactCharge"),
    ("b.slots-1", "b.slots", "exactCharge"),
])
check("Trailers", [
    ("then .done rev.reverse []", "then .done rev []", "roundTrip"),
    ("| _ => none", "| .afterCR rev _ => some (rev.reverse,[])\n  | _ => none", "hidden"),
])
