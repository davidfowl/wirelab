"""Read the Blood Expect decision and its exact quota callee before optimization."""
from pathlib import Path
import hashlib,re,sys

TEMPLATES=Path(__file__).with_name("ir")

def definitions(modules,name):
    symbol='@blood$wire_wire.'+name+'$'
    pattern=r'^define ([^ ]+) [^\n]*'+re.escape(symbol)+r'([0-9a-f]{32})\([^\n]*\n.*?^}\n'
    copies=[(file,m) for file,text in modules.items() for m in re.finditer(pattern,text,re.M|re.S)]
    primary=[(file,m) for file,m in copies if m[1] in ('internal','hidden')]
    if len(primary)!=1:
        raise ValueError('Missing or duplicate primary '+name)
    owner,body=primary[0]
    for path,text in modules.items():
        if symbol not in text: continue
        if body[1]=='internal' and path!=owner:
            raise ValueError('Nonlocal internal '+name)
        if symbol in text.replace(symbol+body[2]+'(',''):
            raise ValueError('Mismatched reference '+name)
    return body[2], [m for _,m in copies]

def compare(name,m,constants):
    expected=(TEMPLATES/(name+'.template')).read_text().replace('$HASH','$'+m[2])
    if m[1] not in ('internal','hidden','available_externally'):
        raise ValueError('Unexpected linkage '+name)
    expected=expected.replace('define internal ','define '+m[1]+' ',1)
    if m[1]=='available_externally':
        expected=expected.replace(' align 64 #0 {',' #0 {')
        # A cached shard can contain an inline copy without the primary
        # definition's progress attributes. Still compare the entire body,
        # including its bound, with the unique primary definition.
        if name == 'upload_limit':
            expected=expected.replace(' willreturn mustprogress #0 {',' #0 {')
    for key,v in constants.items():
        expected=expected.replace(key,str(v))
    if m[0]!=expected:
        raise ValueError('Unrecognized body '+name)
    print(name,m[1],hashlib.sha256(m[0].encode()).hexdigest())

def number(m,pattern,bits=64):
    values=re.findall(pattern,m[0])
    if len(values)!=1 or int(values[0])>=2**bits: raise ValueError(pattern)
    return int(values[0])

def read(modules):
    callee,limits=definitions(modules,'upload_limit')
    _,gates=definitions(modules,'gate')
    primary, = (m for m in limits if m[1] in ('internal', 'hidden'))
    bound=number(primary,r'ret i64 (\d+)')
    for m in limits: compare('upload_limit',m,{'BOUND':bound})
    statuses={f'STATUS{i}':number(gates[0],rf'icmp \w+ i64 %r_{i}, (\d+)') for i in (11,15,18)}
    cells={f'CELL{i}':number(gates[0],rf'store i8 (\d+), ptr %mtf_{i},',8) for i in range(6)}
    for m in gates: compare('gate',m,{'$CALLEE':'$'+callee,**statuses,**cells})
    return [bound,*statuses.values()],list(cells.values())

def extract(folder,dest):
    modules={p:p.read_text() for p in Path(folder).glob('*.ll')}
    thresholds,cells=read(modules)
    out=['namespace BloodGrantBytes']
    for name,value in zip(('quota','grant','firstHint','firstFinal'),thresholds,strict=True):
        out.append(f'def {name} : Nat := {value}')
    out.extend([f'def cells : List Nat := {cells}','end BloodGrantBytes'])
    Path(dest).write_text('\n'.join(out)+'\n')
    print('Blood grant thresholds',thresholds,'table',cells)

if __name__=='__main__': extract(*sys.argv[1:])
