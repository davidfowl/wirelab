"""Replay the direct .NET 11 build under two different absolute paths."""
from pathlib import Path
import hashlib,shutil,subprocess,tempfile
project=Path(__file__).resolve().parents[1]
src=project/'direct/csharp'
def build(folder):
    folder.mkdir()
    for path in [*src.glob('*.cs'),src/'Direct.csproj']: shutil.copyfile(path,folder/path.name)
    subprocess.run(['dotnet','build','-c','Release'],cwd=folder,check=True)
    out=folder/'bin/Release/net11.0'
    policy=subprocess.check_output(['dotnet',str(out/'Direct.dll'),'policy'],timeout=10)
    if len(policy.splitlines())!=48: raise ValueError('missing modes')
    hashes={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(out.iterdir()) if path.is_file()}
    for k,v in hashes.items():print(folder.name,k,v)
    return policy,hashes

with tempfile.TemporaryDirectory(dir=project.parent/'scratch') as tmp:
    d=Path(tmp)
    shutil.copyfile(project/'global.json',d/'global.json')
    print('SDK',subprocess.check_output(['dotnet','--version'],cwd=d,text=True).strip())
    a=build(d/'first')
    b=build(d/'different-root')
    if a!=b:raise ValueError('build outputs or modes differ')
    print('Two clean roots, identical .NET outputs and 48 modes.')
