"""Recognize three complete unoptimized Blood LLVM functions. Fail closed on layout changes."""
from pathlib import Path
import hashlib,re,sys
TEMPLATES=Path(__file__).with_name('ir')

def expand(name,cells):
    n,bits,base,slot={'select':(48,8,63,2),
                      'coding_step':(10,64,22,2)}[name]
    if len(cells)!=n or any(x<0 or x>=2**bits for x in cells): raise ValueError(name)
    lines=[]
    if name=='select':
        for i,v in enumerate(cells):
            lines.append(f'  %r_{15+i} = select i1 true, i8 {v}, i8 {v}')
        lines.append('  call void @llvm.lifetime.start.p0(i64 48, ptr %slot_3)')
    for i,v in enumerate(cells):
        addr=f'%mtf_{i+slot}'
        lines.append(f'  {addr} = getelementptr inbounds [{n} x i{bits}], ptr %areg_{base}, i64 0, i32 {i}')
        value=f'%r_{15+i}' if name=='select' else str(v)
        lines.append(f'  store i{bits} {value}, ptr {addr}, align {bits//8}')
    return '\n'.join(lines)

def decode(name,fn):
    # Constants are candidates until the WHOLE function matches, including
    # slot, bounds, overflow flags, store indices, operands and return.
    if name=='line_step':
        cells=list(map(int,re.findall(r'icmp (?:eq|ne|uge) i8 %r_\d+, (\d+)',fn)))
    elif name=='select':
        cells=[int(v) for i,v in re.findall(r'^  %r_(\d+) = select i1 true, i8 (\d+),',fn,re.M) if int(i)>=15]
    else:
        cells=list(map(int,re.findall(r'^  store i(?:8|64) (\d+), ptr %mtf_',fn,re.M)))
    template=(TEMPLATES/(name+'.template')).read_text()
    if name=='line_step':
        if len(cells)!=5 or any(v>=256 for v in cells): raise ValueError('Invalid comparison bounds')
        expected=template
        for i,v in enumerate(cells): expected=expected.replace('LIMIT'+str(i),str(v))
    else:
        expected=template.replace('TABLE',expand(name,cells))
    fn=re.sub(r'\$[a-f0-9]{32}\(',r'$HASH(',fn,count=1)
    if fn.startswith('define internal '):
        expected=expected.replace('define hidden ','define internal ',1)
    if fn.startswith('define available_externally '):
        expected=expected.replace('define hidden ','define available_externally ').replace(' align 64 #0 {',' #0 {')
    if fn!=expected:
        raise ValueError('Unrecognized LLVM layout for '+name)
    return cells

def extract(folder,dest):
    modules=[p.read_text() for p in sorted(Path(folder).glob('*.ll'))]
    lean=['namespace BloodBytes']
    for name in ['select','coding_step','line_step']:
        pattern=r'^define [^\n]*@blood\$wire_wire\.'+name+r'\$([a-f0-9]{32})\([^\n]*\n.*?^}\n'
        copies=[m for mod in modules for m in re.finditer(pattern,mod,re.M|re.S)]
        # Linkage can change when a caller lands in the same LLVM shard.
        # An internal symbol must be unique and all uses must be local.
        internal=[m for m in copies if m[0].startswith('define internal ')]
        if internal:
            symbol='@blood$wire_wire.'+name+'$'
            if len(copies)!=1 or any(symbol in mod and mod is not internal[0].string for mod in modules):
                raise ValueError('Nonlocal or duplicate internal definition for '+name)
        elif sum(m[0].startswith('define hidden ') for m in copies)!=1 or len({m[1] for m in copies})!=1:
            raise ValueError('Expected one definition for '+name)
        tables=[decode(name,m[0]) for m in copies]
        if any(t!=tables[0] for t in tables): raise ValueError('Divergent inline copy')
        print(name,len(copies),'definitions checked',len(tables[0]),'cells',
              hashlib.sha256(copies[0][0].encode()).hexdigest())
        if name=='line_step':
            for key,v in zip(('lf','cr','tab','space','delByte'),tables[0],strict=True):
                lean.append(f'def {key} : Nat := {v}')
        else:
            lean.append(f'def {name} : List Nat := {tables[0]}')
    Path(dest).write_text('\n'.join(lean+['end BloodBytes'])+'\n')

if __name__=='__main__': extract(*sys.argv[1:])
