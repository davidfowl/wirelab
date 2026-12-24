"""Compare compiled 205 gates and check deliberate omissions and changes."""
from pathlib import Path
import hashlib,os,shutil,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from verification.blood_grant import definitions
from verification.reset_extract import extract,translate,cil,DLL

def change(p,old,new):
    src=p.read_text()
    if src.count(old)!=1: raise ValueError(old)
    p.write_text(src.replace(old,new))

def check(tmp):
    env=dict(os.environ,LEAN_PATH=str(tmp))
    if '--boundaries' in sys.argv:
        env['LEAN_PATH']+=os.pathsep+os.environ['LEAN_PATH']
    def lean(name,negative=False):
        p=subprocess.run(['lean','-o',name+'.olean',name+'.lean'],env=env,cwd=tmp,
                         text=True,capture_output=True,timeout=90)
        if negative:
            if p.returncode!=1 or not any("'ResetContent.agreement'" in line and 'sorryAx' in line
                                           for line in p.stdout.splitlines()):
                raise ValueError(p.stdout+p.stderr)
        else:
            if p.returncode or 'sorryAx' in p.stdout: raise ValueError(p.stdout+p.stderr)
            if name!='Policy':print(p.stdout,end='')
    src=tmp/'blood'
    src.mkdir()
    for p in (root/'src/blood').glob('[!.]*.blood'): shutil.copy(p,src)
    ir=tmp/'ir'
    subprocess.run(['blood','build','--emit','ir','-o',str(ir)],cwd=src,check=True)
    inputs=tmp/'ResetBytes.lean'
    extract(ir,inputs)
    for name in ('Policy','ResetContent'): shutil.copy(root/'lean'/(name+'.lean'),tmp)
    for name in ('Policy','ResetBytes','ResetContent'): lean(name)
    if '--boundaries' in sys.argv:
        shutil.copy(root/'lean/ResetBoundary.lean',tmp)
        lean('ResetBoundary')
    original=inputs.read_text()
    print('Extracted inputs',hashlib.sha256(original.encode()).hexdigest())
    rule=(root/'src/rattle/reset/src/lib.rt').read_text()
    short=rule.replace('    ensures { size ≡ 0 → result ≡ 1 }\n','')
    inputs.write_text(original.replace(translate(rule),translate(short)))
    lean('ResetBytes')
    lean('ResetContent',True)
    (tmp/'Gap.lean').write_text('''import ResetBytes
theorem gap : resetSpec 205 0 0 ∧ resetSpec 205 0 1 := by simp [resetSpec]
#print axioms gap
''')
    lean('Gap')
    print('Dropping the positive clause permitted two answers for a zero-length 205')
    # Change one comparison in the emitted LLVM, then re-run the restricted decoder.
    # Shard placement can change linkage. Use the same symbol and copy
    # checks as the extractor, then mutate only the validated function bodies.
    modules = {path: path.read_text() for path in ir.glob('*.ll')}
    _, copies = definitions(modules, 'may_publish')
    for match in copies:
        [path] = [p for p, text in modules.items() if text is match.string]
        change(path, match[0], match[0].replace('icmp eq i64 %r_4, 0', 'icmp eq i64 %r_4, 1'))
    extract(ir,inputs)
    lean('ResetBytes')
    lean('ResetContent',True)
    print('Lean rejected the changed LLVM comparison against one')
    cs=tmp/'csharp'
    cs.mkdir()
    for f in [root/'global.json',root/'src/csharp/Direct.csproj',*(root/'src/csharp').glob('*.cs')]:
        shutil.copy(f,cs)
    change(cs/'Response.cs','status != 205 || size == 0','status != 206 || size == 0')
    subprocess.run(['dotnet','build','-c','Release'],cwd=cs,check=True)
    changed=cil(cs)
    before=cil(root/'src/csharp',False)
    if changed!=before[:2]+[206]+before[3:]: raise ValueError(changed)
    inputs.write_text(original.replace(str(before),str(changed)))
    lean('ResetBytes')
    lean('ResetContent',True)
    print('Lean rejected the rebuilt C# decision testing status 206')
    # Check the actual changed command, not just the extracted method.
    import socket
    from tests.client.client_pipeline import peer,result
    from tests.reset_checks import HEAD,ONE
    with socket.create_server(('127.0.0.1',0)) as listener:
        listener.settimeout(6)
        for folder,expected,exit_code in [(root/'src/csharp',b'',1),(cs,b'205 1\nx',0)]:
            with subprocess.Popen(['dotnet',str(folder/DLL),'request',str(listener.getsockname()[1]),'GET','/sample'],
                                  stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
                try:
                    with peer(listener) as (s,r):
                        if r.readline()!=b'GET /sample HTTP/1.1\r\n': raise ValueError('request')
                        from http.client import parse_headers
                        parse_headers(r)
                        s.sendall(HEAD+ONE)
                        result(p,expected,exit_code)
                finally:
                    if p.poll() is None: p.kill()
    print('Only the changed .NET 11 client published a byte of 205 content')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as folder: check(Path(folder))
