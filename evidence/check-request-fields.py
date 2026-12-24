"""Check current Release IL, then change the gate and its caller separately."""
from pathlib import Path
import json, hashlib, os, select, shutil, socket, subprocess, sys, tempfile
root=Path(__file__).resolve().parents[1]
dll=Path('bin/Release/net11.0/Direct.dll')
inspect=root/'verification/inspect/bin/Release/net11.0/Inspect.dll'
source=root/'src/csharp'
contract=root/'src/rattle/framing/src/lib.rt'

def build(folder):
    subprocess.run(['dotnet','build',str(folder),'-c','Release','--nologo','-v:q'],cwd=root,check=True)

def extract(path):
    return bytes.fromhex(subprocess.check_output(['dotnet',str(inspect),'request-fields',str(path)],text=True))

def inspect_caller(path):
    """Fail closed on a changed local sequence. This is a structural check."""
    report=json.loads(subprocess.check_output(['dotnet',str(inspect),'RequestOnce',str(path)]))
    rows=report['rows']
    code=bytes.fromhex(report['bytes'])
    call,=[i for i,r in enumerate(rows) if r['symbol']=='Wire::Boolean RequestFields(UInt32, Boolean)']
    span=rows[call-10:call+28]
    names='stloc.s ldarg.0 ldfld ldlen conv.i4 ldc.i4.4 sub ldc.i4.2 div ldloc.s call brtrue.s ldc.i4.2 stloc.1 leave ldloc.s brfalse.s'
    if [r['name'] for r in span[:17]]!=names.split(): raise ValueError('gate argument or branch')
    local=[code[span[i]['start']+1] for i in (0,9,15)]
    if len(set(local))!=1 or not span[2]['symbol'].endswith('::System.String[] args'):
        raise ValueError('gate flag or input')
    if span[11]['targets']!=[span[15]['start']]: raise ValueError('gate success')
    end,=span[16]['targets']
    yes=[r for r in rows if span[16]['end']<=r['start']<end]
    if not yes or yes[-1]['end']!=end or any(r['targets'] for r in yes):
        raise ValueError('length branch')
    if [r['symbol'] for r in yes if r['name']=='ldstr']!=['Content-Length: ','\r\n']:
        raise ValueError('length literals')
    if sum(r['name']=='callvirt' and r['symbol']=='BodyBuffer::Int64 get_Length()' for r in yes)!=1:
        raise ValueError('missing size read')
    inbound=[(r['start'],t) for r in rows for t in r['targets'] if span[0]['start']<t<end]
    if inbound!=[(span[11]['start'],span[15]['start'])] or any(span[0]['start']<t<end for t in report['roots']):
        raise ValueError('unexpected entry')
    print('RequestOnce.MoveNext',hashlib.sha256(code).hexdigest(),'gate',span[10]['start'],'flag local',local[0])

def observe(path,should_connect):
    with socket.socket() as peer:
        peer.bind(('127.0.0.1',0))
        peer.listen()
        port=str(peer.getsockname()[1])
        args=['dotnet',str(path),'request',port,'POST','/',*['X','v']*98]
        with subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE) as p:
            try:
                if should_connect:
                    peer.settimeout(8)
                    conn,_=peer.accept()
                    with conn:
                        conn.settimeout(5)
                        raw=b''
                        while not raw.endswith(b'\r\n\r\n'):
                            block=conn.recv(8192)
                            if not block or len(raw)+len(block)>65536: raise RuntimeError(raw)
                            raw+=block
                        lines=raw[:-4].split(b'\r\n')[1:]
                        if len(lines)!=101 or lines[-1]!=b'Content-Length: 0': raise RuntimeError(lines)
                        conn.sendall(b'HTTP/1.1 431 Request Header Fields Too Large\r\nContent-Length: 0\r\n\r\n')
                out=p.communicate(timeout=8)[0]
                if (p.returncode,out)!=((0,b'431 0\n') if should_connect else (2,b'')):
                    raise RuntimeError((p.returncode,out))
                if select.select([peer],[],[],0)[0]: raise RuntimeError('Unexpected connection')
            finally:
                if p.poll() is None: p.kill()

def run(work):
    env=dict(os.environ,LEAN_PATH=str(work))
    def compile(name,expected=True):
        p=subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=work,env=env,capture_output=True,text=True)
        if expected:
            if p.returncode or 'sorryAx' in p.stdout: raise RuntimeError(p.stdout+p.stderr)
            print(p.stdout.strip())
        elif p.returncode!=1 or "'RequestFieldsIL.compiled' depends on axioms:" not in p.stdout or 'sorryAx' not in p.stdout:
            raise RuntimeError(p.stdout+p.stderr)
    def write(code):
        (work/'RequestFieldBytes.lean').write_text('def fieldBytes : List Nat := '+str(list(code))+'\n')
        compile('RequestFieldBytes')
    print('Direct.dll',hashlib.sha256((source/dll).read_bytes()).hexdigest())
    original=extract(source/dll)
    print('RequestFields',original.hex())
    print('framing',hashlib.sha256(contract.read_bytes()).hexdigest())
    subprocess.run([sys.executable,str(root/'verification/grant_contract.py'),str(contract),str(work/'RequestFieldSpec.lean'),'--request-fields'],check=True)
    compile('RequestFieldSpec')
    write(original)
    for name in ['StrictLine','Sections','SectionWire','RequestOnce','RequestFieldsIL']:
        shutil.copy(root/'lean'/(name+'.lean'),work)
        compile(name)
    inspect_caller(source/dll)
    observe(source/dll,False)
    print('Empty POST with 98 extra fields refused before connect.')
    shutil.copy(root/'global.json',work)
    for name,before,after in [('gate','97u : 98u','98u : 98u'),('caller','/ 2), length)','/ 2), false)')]:
        dest=work/name
        dest.mkdir()
        for f in [*source.glob('*.cs'),*source.glob('*.csproj')]: shutil.copy(f,dest)
        file=dest/'RequestOnce.cs'
        text=file.read_text()
        if text.count(before)!=1: raise ValueError('Changed mutation site')
        file.write_text(text.replace(before,after))
        build(dest)
        code=extract(dest/dll)
        if (code==original)!=(name=='caller'): raise ValueError('Unexpected gate IL')
        write(code)
        compile('RequestFieldsIL',name=='caller')
        if name=='caller':
            try: inspect_caller(dest/dll)
            except ValueError as exc:
                if str(exc)!='gate argument or branch': raise
                print('Caller inspection caught the incorrect argument')
            else: raise RuntimeError('Caller control escaped')
        observe(dest/dll,True)
        print(name, 'proof rejected' if name=='gate' else 'proof still passes', 'and 101 fields reached loopback')
if __name__=='__main__':
    build(source)
    build(root/'verification/inspect')
    with tempfile.TemporaryDirectory() as tmp: run(Path(tmp))
