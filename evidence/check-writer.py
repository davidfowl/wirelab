"""Change each writer argument in a separate build and replay the corresponding stall."""
from pathlib import Path
import os,shutil,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from verification.writer_path import extract
from tests.client.source_end_checks import test,OK
dll=Path('bin/Release/net11.0/Direct.dll')

def check(tmp):
    source=root/'src/csharp'
    shutil.copy(root/'global.json',tmp)
    for f in [source/'Direct.csproj',*source.glob('*.cs')]: shutil.copy(f,tmp)
    env=dict(os.environ,LEAN_PATH=str(tmp))
    def lean(*args):
        return subprocess.run(['lean',*args],env=env,cwd=tmp,capture_output=True,text=True,timeout=60)
    proof=(root/'lean/WriterPath.lean').read_text()
    (tmp/'WriterPath.lean').write_text(proof)
    for phase,call,reply in [('original',None,None),('head','Head(false)',b''),('body','Pump(mode, size, stage)',OK[:-1])]:
        if call:
            original=(source/'Upload.cs').read_text()
            old='WhileSending('+call+', writer)'
            if original.count(old)!=1: raise RuntimeError(old)
            (tmp/'Upload.cs').write_text(original.replace(old,'WhileSending('+call+', null)'))
            subprocess.run(['dotnet','build','-c','Release','-t:Rebuild'],cwd=tmp,check=True)
        assembly=(tmp if call else source)/dll
        extract(assembly,tmp/'WriterBytes.lean')
        result=lean('-o','WriterBytes.olean','WriterBytes.lean')
        if result.returncode: raise RuntimeError(result.stdout+result.stderr)
        result=lean('WriterPath.lean')
        if not call:
            if result.returncode or 'sorryAx' in result.stdout: raise RuntimeError(result.stdout+result.stderr)
            print(result.stdout.strip())
            continue
        if result.returncode!=1 or not any("'WriterPath.both'" in l and 'sorryAx' in l for l in result.stdout.splitlines()):
            raise RuntimeError(result.stdout+result.stderr)
        wrong=proof.replace(phase+' = some .saved',phase+' = some .absent')
        (tmp/'Witness.lean').write_text(wrong)
        witness=lean('Witness.lean')
        if witness.returncode or 'sorryAx' in witness.stdout: raise RuntimeError(witness.stdout+witness.stderr)
        before=test(['dotnet',str(source/dll)],False,True,reply)
        after=test(['dotnet',str(assembly)],False,True,reply,True)
        print('Lean identified missing writer at',phase,'original',before,'changed',after,flush=True)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as folder: check(Path(folder))
