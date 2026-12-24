"""Run with LEAN_PATH containing BloodBytes and the two implementation bridges."""
from pathlib import Path
import subprocess,tempfile
src=(Path(__file__).resolve().parents[1]/'lean/BloodIR.lean').read_text()
original='xs.foldl (feed f cap) s'
changed='xs.foldl (fun prev part => feed f cap (match prev with | .cr rev => .scan rev | other => other) part) s'
if src.count(original)!=1: raise ValueError('unrecognized scanner fold')
with tempfile.TemporaryDirectory() as d:
    path=Path(d)/'Changed.lean'
    def check(text):
        path.write_text(text)
        return subprocess.run(['lean',str(path)],text=True,capture_output=True)
    mutation=src.replace(original,changed)
    p=check(mutation)
    for name in ['sameState','exactBoundary']:
        if p.returncode!=1 or not any('BloodIR.'+name+"'" in s and 'sorryAx' in s for s in p.stdout.splitlines()):
            raise RuntimeError(p.stdout+p.stderr)
    # Distinguish a proof-script mismatch from a false theorem. Check both
    # executions by reduction, using the extracted Blood decision table.
    p=check(mutation.split('theorem flattenReads')[0]+'''
theorem lostCR :
    reads line 0 (.scan []) [[13],[10]] = .bad ∧
    reads line 0 (.scan []) [[13,10]] = .done [] [] := by
  exact ⟨rfl,rfl⟩
#print axioms lostCR
end BloodIR
''')
    if p.returncode or 'sorryAx' in p.stdout or 'BloodIR.lostCR' not in p.stdout:
        raise RuntimeError(p.stdout+p.stderr)
    print('Clearing pending CR invalidated sameState and exactBoundary.')
    print(p.stdout.strip().splitlines()[-1])
    print('Checked witness for the mutated scanner. Two reads fail, one read completes.')
