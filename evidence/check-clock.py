"""Check deadline properties and a concrete counterexample for an idle timer."""
import subprocess,tempfile
from pathlib import Path
src=(Path(__file__).resolve().parents[1]/'lean/PhaseClock.lean').read_text()
with tempfile.TemporaryDirectory() as work:
    path=Path(work)/'Clock.lean'
    def lean(text):
        path.write_text(text)
        return subprocess.run(['lean',str(path)],capture_output=True,text=True)
    ok=lean(src)
    if ok.returncode or 'sorryAx' in ok.stdout: raise RuntimeError(ok.stdout+ok.stderr)
    print(ok.stdout.strip())
    old='remaining (left-gap) later'
    if src.count(old)!=1: raise ValueError(old)
    altered=src.replace(old,'remaining left later')
    bad=lean(altered)
    if bad.returncode!=1 or not any("PhaseClock.absolute'" in s and 'sorryAx' in s for s in bad.stdout.splitlines()):
        raise RuntimeError(bad.stdout+bad.stderr)
    witness=lean(altered.split('theorem absolute')[0]+'''
theorem idle :
    remaining 10000 [5000,5000] = some 10000 ∧
    remaining 10000 [10000] = none := by exact ⟨rfl,rfl⟩
#print axioms idle
end PhaseClock
''')
    if witness.returncode or 'sorryAx' in witness.stdout: raise RuntimeError(witness.stdout+witness.stderr)
    print('Lean rejected the renewed timer and checked the two-gap witness.')
    print(witness.stdout.strip())
