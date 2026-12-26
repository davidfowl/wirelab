"""Check the compiled exception filter and reverse it in a temporary build."""
from pathlib import Path
import os,subprocess,sys,socket,shutil,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.eof_path import extract
from tests.direct_checks import POST,TE,CS,server
from tests.streaming.stream_checks import response

def cut(cmd,changed):
    with server(cmd,18094),socket.create_connection(('127.0.0.1',18094),timeout=6) as s,s.makefile('rb') as r:
        s.sendall(POST+b'Expect: 100-continue\r\n'+TE)
        response(r,100)
        s.sendall(b'1\r\na\r\n0\r\n\r')
        s.shutdown(socket.SHUT_WR)
        if not changed:
            h=response(r,400)
            assert h['Connection']=='close' and h['Content-Length']=='0'
        assert r.read(1)==b''

def check(work):
    cs=ROOT/'src/csharp'
    dll=Path('bin/Release/net11.0/Direct.dll')
    for src in [ROOT/'global.json',cs/'Direct.csproj',*cs.glob('*.cs')]: shutil.copy(src,work)
    p=work/'Server.cs'
    original='catch (EndOfStreamException ex) when (!committed)'
    assert p.read_text().count(original)==1
    p.write_text(p.read_text().replace(original,original.replace('!committed','committed')))
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    env=dict(os.environ,LEAN_PATH=str(work))
    for module in ('LocalIL', 'Chunks', 'Writes', 'ChunkStream'):
        shutil.copy(ROOT/'lean'/(module+'.lean'),work)
        subprocess.run(['lean','-o',module+'.olean',module+'.lean'],cwd=work,env=env,check=True)
    proof=ROOT/'lean/EOFIL.lean'
    for changed,project in [(False,cs),(True,work)]:
        extract(project/dll,work/'EOFBytes.lean')
        subprocess.run(['lean','-o','EOFBytes.olean','EOFBytes.lean'],cwd=work,env=env,check=True)
        p=subprocess.run(['lean',str(proof)],cwd=work,env=env,text=True,capture_output=True)
        if not changed:
            assert p.returncode==0 and 'sorryAx' not in p.stdout,p.stdout+p.stderr
            print(p.stdout)
        else:
            for name in ['translates','beforeCommit','cut']:
                assert p.returncode==1 and any('EOFIL.'+name in line and 'sorryAx' in line for line in p.stdout.splitlines()),p.stdout+p.stderr
            (work/'WrongEOF.lean').write_text(proof.read_text().split('theorem translates')[0]+'''
theorem wrong : onBodyEOF false = some .silentClose := by rfl
#print axioms wrong
end EOFIL
''')
            subprocess.run(['lean','WrongEOF.lean'],cwd=work,env=env,check=True)
    cut(CS,False)
    cut(['dotnet',str(work/dll),'serve'],True)
    print('Lean rejected the reversed filter. After 100, only the original sent 400 on loss of the final LF.')

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp: check(Path(tmp))
