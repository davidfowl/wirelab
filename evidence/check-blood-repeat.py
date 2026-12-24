"""Compare ordinary Blood builds in two fresh workspaces, without a shared project store."""
import argparse,hashlib,shutil,subprocess,tempfile
from pathlib import Path
project=Path(__file__).resolve().parents[1]
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
parser=argparse.ArgumentParser()
parser.add_argument('--install',action='store_true')
args=parser.parse_args()
src=sorted((project/'direct/blood').glob('[!.]*.blood'))
print('blood',digest(Path(shutil.which('blood'))))
manifest=''.join(digest(p)+' '+p.name+'\n' for p in src)
print(len(src),'source files',hashlib.sha256(manifest.encode()).hexdigest())
def build(d):
    d.mkdir()
    for p in src: shutil.copyfile(p,d/p.name)
    if ''.join(digest(d/p.name)+' '+p.name+'\n' for p in src)!=manifest: raise ValueError('source copy changed')
    subprocess.run(['blood','build','-o','wire'],cwd=d,check=True)
    path=d/'wire'
    result=subprocess.check_output([str(path),'policy'],timeout=5)
    assert len(result.splitlines())==48
    print(d.name,digest(path),path.stat().st_size,'bytes')
    return result,path.read_bytes()
with tempfile.TemporaryDirectory(dir=project.parent/'scratch') as tmp:
    a=build(Path(tmp)/'first')
    b=build(Path(tmp)/'different-root')
    if a[0]!=b[0]: raise ValueError('disagree on policy')
    if a[1]!=b[1]: raise ValueError('different binaries')
    print('Two independent fresh native builds produced identical bytes and all 48 policy answers agreed.')

    expected=subprocess.check_output(['lean','--run','lean/Policy.lean'],cwd=project)
    if a[0]!=expected: raise ValueError('disagree with Lean')
    print('All answers agree with Lean.')
    if args.install:
        dest=project/'direct/blood'
        current=sorted(dest.glob('[!.]*.blood'))
        if ''.join(digest(p)+' '+p.name+'\n' for p in current)!=manifest:
            raise ValueError('source changed during build')
        with tempfile.TemporaryDirectory(dir=dest) as stage:
            exe=Path(stage)/'wire'
            exe.write_bytes(a[1])
            exe.chmod(0o700)
            exe.replace(dest/'wire')
