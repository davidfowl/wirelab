"""Compare C# Release callers with a decision model and two live counterexamples."""
from pathlib import Path
import hashlib,os,shutil,socket,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from verification import eof_path,head_path
from tests.direct_checks import server
from tests.server.head_eof_checks import reply

def probe(dll,prefix,expected):
    with server(['dotnet',str(dll),'serve'],18094):
        with socket.create_connection(('127.0.0.1',18094),timeout=6) as s,s.makefile('rb') as r:
            s.sendall(prefix)
            s.shutdown(socket.SHUT_WR)
            if expected: reply(r,400)
            if r.read(1)!=b'': raise ValueError('unexpected response')
    print('Request bytes',len(prefix),'response',400 if expected else 'silent')

def build(src,work):
    work.mkdir()
    for pattern in ['*.cs','*.csproj']:
        for p in src.glob(pattern): shutil.copyfile(p,work/p.name)

def compile_project(work):
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    return work/'bin/Release/net11.0'

def run(tmp):
    shutil.copy(root/'global.json',tmp)
    # Rebuild the EOF model's imports once. Standalone runs should never
    # require objects left behind by the full verification suite.
    for module in ('Chunks', 'Writes', 'ChunkStream'):
        shutil.copy(root/'lean'/(module+'.lean'),tmp)
        subprocess.run(['lean','-o',module+'.olean',module+'.lean'],cwd=tmp,
                       env=dict(os.environ,LEAN_PATH=str(tmp)),check=True)
    build(root/'verification/inspect',tmp/'inspect')
    inspector=compile_project(tmp/'inspect')/'Inspect.dll'
    eof_path.INSPECT=inspector
    prefix=b'GET /health HTTP/1.1\r\n'
    for name,old,new in [('baseline','',''),('idle','true','false'),('fields','false','true')]:
        work=tmp/name
        build(root/'src/csharp',work)
        source=work/'Server.cs'
        if old:
            text=source.read_text()
            change='await RequestLine('+old+')'
            if text.count(change)!=1: raise ValueError(change)
            source.write_text(text.replace(change,'await RequestLine('+new+')'))
        dll=compile_project(work)/'Direct.dll'
        print(name,hashlib.sha256(dll.read_bytes()).hexdigest())
        eof_path.extract(dll,work/'EOFBytes.lean')
        head_path.extract(inspector,dll,work/'HeadBytes.lean')
        env=dict(os.environ,LEAN_PATH=str(work)+os.pathsep+str(tmp))
        for module in ('EOFBytes','HeadBytes','EOFIL'):
            if module=='EOFIL': shutil.copy(root/'lean/EOFIL.lean',work)
            subprocess.run(['lean','-o',module+'.olean',module+'.lean'],cwd=work,env=env,check=True)
        p=subprocess.run(['lean',str(root/'lean/HeadEOF.lean')],cwd=work,env=env,capture_output=True,text=True)
        if not old:
            if p.returncode or 'sorryAx' in p.stdout: raise ValueError(p.stdout+p.stderr)
            print(p.stdout)
            probe(dll,b'',False)
            probe(dll,prefix,True)
        else:
            if p.returncode!=1 or not any("'HeadEOF."+name+"'" in line and 'sorryAx' in line
                                         for line in p.stdout.splitlines()):
                raise ValueError(p.stdout+p.stderr)
            print('Lean rejected wrong caller at',name)
            probe(dll,b'' if name=='idle' else prefix,name=='idle')

with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as folder: run(Path(folder))
