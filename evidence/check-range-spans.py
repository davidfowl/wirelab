"""Change the immutable representation in isolated builds. Leave all range decisions intact."""
from itertools import product, permutations
from pathlib import Path
import os
import filecmp
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import server
from tests.server.range_checks import observe, R, CR

TEXT=''.join(f'{i:02x}' for i in range(65))
N=len(TEXT)

def change(path,before,after):
    src=path.read_text()
    assert src.count(before)==1,(path,before)
    path.write_text(src.replace(before,after))

def builds(work,mode):
    cs=work/'cs'
    cs.mkdir()
    src=ROOT/'src/csharp'
    for f in [ROOT/'global.json',src/'Direct.csproj',*src.glob('*.cs')]:
        shutil.copy(f,cs)
    change(cs/'Server.cs','ranges.Select(3)',f'ranges.Select({N})')
    change(cs/'Server.cs',r'"ok\n"u8',f'"{TEXT}"u8')
    change(cs/'Methods.cs','bytes */3',f'bytes */{N}')
    subprocess.run(['dotnet','build','-c','Release'],cwd=cs,check=True)
    yield ['dotnet',str(cs/'bin/Release/net11.0/Direct.dll'),'serve'],18094,'.NET'

    blood=work/'blood'
    blood.mkdir()
    for f in (ROOT/'src/blood').glob('[!.]*.blood'):
        shutil.copy(f,blood)
    change(blood/'request.blood','range_plan(value, 3,',f'range_plan(value, {N},')
    change(blood/'ranges.blood',r'b"ok\n"',f'b"{TEXT}"')
    change(blood/'ranges.blood','"/3',f'"/{N}')
    change(blood/'reply.blood','bytes */3',f'bytes */{N}')
    for route,old,new in [('Head','',''),('Health',r'ok\n',TEXT)]:
        prefix=f'.{route} => tx.push_str("'
        change(blood/'reply.blood',prefix+r'3\r\n\r\n'+old,prefix+str(N)+r'\r\n\r\n'+new)
    subprocess.run(['blood','build','-o','wire'],cwd=blood,check=True)
    yield [str(blood/'wire'),'serve'],18095,'Blood'

    shutil.copytree(ROOT/'src/rattle/src',work/'src')
    main=work/'src/main.rs'
    change(main,'ranges::select(&h.fields,3)',f'ranges::select(&h.fields,{N})')
    change(main,r'b"ok\n"',f'b"{TEXT}"')
    change(main,'bytes */3',f'bytes */{N}')
    if mode=='compat':
        subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','compat'],cwd=work,check=True)
        yield [str(work/'compat')],18092,'Rust compatibility'
    else:
        # A temporary package shares the already checked standard library with
        # the production target. Keep both the changed main and grant isolated.
        project=ROOT/'src/rattle'
        with tempfile.TemporaryDirectory(prefix='span_',dir=project) as stage:
            pkg=Path(stage)
            shutil.copytree(work/'src',pkg/'src')
            shutil.copy(project/'BUILD.bazel',pkg)
            shutil.copytree(project/'examples',pkg/'examples')
            for crate in ('grant','lines','framing','chain','reset','clock'):
                shutil.copytree(project/crate,pkg/crate)
                change(pkg/'BUILD.bazel',f'//{crate}:{crate}',f'//{pkg.name}/{crate}:{crate}')
            subprocess.run(['bazel','--output_user_root='+os.environ['XDG_CACHE_HOME']+'/bazel','--batch','build',f'//{pkg.name}:wire'],cwd=project,check=True)
            binary=project/'bazel-bin'/pkg.name/'wire'
            if not filecmp.cmp(binary,binary.with_suffix('.verdict'),shallow=False):
                raise ValueError('Range fixture differs from its verdict')
            yield [str(binary)],18092,'Rattle'

def cases():
    # Pair all forms with both left and right gaps near the threshold.
    choices=[]
    for a in (0,1,2,63,64,65,66,127,128,129,130,131):
        choices.extend([(f'{a}-{a}',{a} if a<N else set()),
                        (f'{a}-',set(range(a,N))),
                        (f'-{a}',set(range(max(0,N-a),N)))])
    yield from product(choices,repeat=2)
    for middle in (63,64,65):
        yield from permutations([(f'{x}-{x}',{x}) for x in (0,middle,128)])

def decision(items):
    seen=set()
    for _,positions in items:
        seen.update(positions)
        ordered=sorted(seen)
        # Count absent positions between adjacent requested octets in every prefix.
        if any(len(range(a+1,b))>=64 for a,b in zip(ordered,ordered[1:])):
            return 200,None
    return (206,(min(seen),max(seen))) if seen else (416,None)

def main(mode):
    assert mode in ('native','compat')
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        for cmd,port,label in builds(Path(tmp),mode):
            counts={200:0,206:0,416:0}
            with server(cmd,port):
                for items in cases():
                    status,span=decision(items)
                    fields=R+','.join(x for x,_ in items).encode()+CR
                    observe(port,fields,status,span,data=TEXT.encode())
                    counts[status]+=1
                for k in range(1,N+3):
                    start=max(0,N-k)
                    for value in (f'-{k}',f'{start}-',f'{start}-{N-1}',f'{start}-{N+1000}'):
                        observe(port,R+value.encode()+CR,206,(start,N-1),data=TEXT.encode())
            print(label,4*(N+2),'equivalent tail requests matched exact offsets and bytes')
            print(label,N,'octets, verified spans, full follow-up and EOF',counts)

if __name__=='__main__': main(sys.argv[1] if len(sys.argv)>1 else 'native')
