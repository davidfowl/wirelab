"""Replay the native program with a weakened field contract and an erroneous sender."""
from pathlib import Path
from hashlib import sha256
import argparse, os, runpy, select, shutil, socket, subprocess, sys, tempfile

root=Path(__file__).resolve().parents[1]
replay=runpy.run_path(str(root/'evidence/check-rattle-repeat.py'))
out=replay['out']
project=root/'src/rattle'

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def observe(binary,over):
    with socket.socket() as peer:
        peer.bind(('127.0.0.1',0))
        peer.listen()
        port=str(peer.getsockname()[1])
        args=[str(binary),'request',port,'POST','/',*['X','v']*98]
        with subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE) as proc:
            try:
                if over:
                    peer.settimeout(5)
                    conn,_=peer.accept()
                    with conn:
                        conn.settimeout(5)
                        raw=b''
                        while not raw.endswith(b'\r\n\r\n'):
                            data=conn.recv(8192)
                            if not data or len(raw)+len(data)>65536: raise ValueError(raw)
                            raw+=data
                        expected=(f'POST / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n'.encode()
                                  + b'X: v\r\n'*98 + b'Content-Length: 0\r\n\r\n')
                        if raw!=expected: raise ValueError(raw)
                        conn.sendall(b'HTTP/1.1 431 Request Header Fields Too Large\r\nContent-Length: 0\r\n\r\n')
                data=proc.communicate(timeout=5)[0]
                if (proc.returncode,data)!=((0,b'431 0\n') if over else (1,b'')):
                    raise ValueError((proc.returncode,data))
                if select.select([peer],[],[],0)[0]: raise ValueError('unexpected connection')
            finally:
                if proc.poll() is None: proc.kill()
        print('Observed', '101 fields on loopback' if over else 'refusal before connect')

def mutate(work):
    src=project/'framing/src/lib.rt'
    print('original framing',digest(src))
    clause='    ensures { extra ≡ 98 → length ≡ true → result ≡ 0 }\n'
    guard='if extra < 98 {'
    text=src.read_text()
    if text.count(clause)!=1 or text.count(guard)!=1: raise ValueError('mutation sites changed')
    wrong=text.replace(guard,'if extra <= 98 {')
    weak=wrong.replace(clause,'')
    for name,source in [('Full',text),('Weak',weak)]:
        path=work/(name+'.rt')
        path.write_text(source)
        module=work/(name+'.lean')
        subprocess.run([sys.executable,str(root/'verification/grant_contract.py'),str(path),str(module),'--request-fields'],check=True)
        spec=module.read_text().replace('def fieldSpec ',f'def {name.lower()}Spec ')
        module.write_text(spec)
        print(name,digest(path),digest(module))
    env=dict(os.environ,LEAN_PATH=str(work))
    shutil.copy(root/'lean/RequestWeak.lean',work)
    for name in ('Full','Weak','RequestWeak'):
        p=subprocess.run(['lean','-o',name+'.olean',name+'.lean'],env=env,cwd=work,text=True,capture_output=True)
        if p.returncode or 'sorryAx' in p.stdout: raise RuntimeError(p.stdout+p.stderr)
        if p.stdout: print(p.stdout.strip())
    return wrong,weak

def run(work,dependencies,original):
    wrong,weak=mutate(work)
    observe(original,False)
    graph=replay['plan']['query'](dependencies)
    replay['plan']['audit'](graph,project)
    base=(dependencies/'bazel-out').resolve().parent
    (work/out/'framing').mkdir(parents=True)
    for name in ('external','grant','lines','chain','upgrade','reset','clock','declaration','outbound'):
        (work/out/name).symlink_to((base/out/name).resolve(strict=True))
    (work/'external').mkdir()
    for mapping in (root/'evidence/rattle-logic.txt').read_text().splitlines():
        dep=Path(mapping.split('=',1)[1]).parts[1]
        link=work/'external'/dep
        if not link.exists(): link.symlink_to((base/'external'/dep).resolve(strict=True))
    for folder in ('src','framing/src','framing/proofs','fixture/proofs'):
        shutil.copytree(project/folder,work/folder)
    src=work/'framing/src/lib.rt'
    steps=list(replay['applications'](graph))
    # Use a distinct output tree for the failed proof. No rejected object
    # or intermediate result should enter the final successful build.
    for attempt in ('strict','weakened'):
        src.write_text(wrong if attempt=='strict' else weak)
        for package,stage,args in steps:
            if package not in ('framing','wire'): continue
            artifact=work/args[args.index('--output')+1]
            print(attempt,package,stage,flush=True)
            p=subprocess.run(args,cwd=work,capture_output=True,text=True)
            if attempt=='strict' and package=='framing' and stage=='Theorem':
                goals=[l for l in (p.stdout+p.stderr).splitlines() if l.strip().startswith('goal ') and
                       'extra ≡ 98 → length ≡ true → result ≡ 0' in l]
                if p.returncode!=1 or artifact.exists() or not goals: raise RuntimeError(p.stdout+p.stderr)
                print('Rejected',goals[0])
                (work/out/'framing').rename(work/'rejected')
                (work/out/'framing').mkdir()
                break
            if p.returncode: raise RuntimeError(p.stdout+p.stderr)
            print(artifact.name,digest(artifact))
    binary=work/'wire'
    shutil.copyfile(work/out/'wire.verdict',binary)
    binary.chmod(0o700)
    observe(binary,True)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--dependencies',type=Path,default=project)
    cli.add_argument('--original',type=Path,default=project/'bazel-bin/wire')
    opts=cli.parse_args()
    with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as tmp:
        run(Path(tmp),opts.dependencies.resolve(),opts.original.resolve())
