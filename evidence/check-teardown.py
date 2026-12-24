"""Check the teardown model and deliberate timing / size changes."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
src=(root/'lean/Teardown.lean').read_text()
def check(src):
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'Teardown.lean'
        p.write_text(src)
        return subprocess.run(['lean',str(p)],capture_output=True,text=True)
good=check(src)
if good.returncode or 'sorryAx' in good.stdout: raise RuntimeError(good.stdout+good.stderr)
print(good.stdout.strip())
for old,new,label in [('r.start < cutoff &&','r.start ≤ cutoff &&','read at cutoff'),
                      ('r.bytes ≤ 8192','r.bytes ≤ 8193','oversized read')]:
    if src.count(old)!=1: raise ValueError(old)
    changed=check(src.replace(old,new))
    diagnostic="x.start < cutoff : Prop" if label=="read at cutoff" else "omega could not prove"
    if changed.returncode!=1 or diagnostic not in changed.stdout or 'error: unexpected' in changed.stdout:
        raise RuntimeError(changed.stdout+changed.stderr)
    print('Lean rejected',label,'against the independent bound')
