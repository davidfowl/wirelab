"""Closed instruction shapes for the post-framing 205 decision."""
from pathlib import Path
import re,hashlib,json,subprocess
from verification.blood_grant import definitions,number,compare
ROOT=Path(__file__).resolve().parents[1]
DLL=Path('bin/Release/net11.0/Direct.dll')
def cil(folder,callers=True):
    def read(mode):
        return subprocess.check_output(['dotnet',str(ROOT/'verification/inspect/bin/Release/net11.0/Inspect.dll'),
                                       mode,str(folder/DLL)],text=True)
    data=bytes.fromhex(read('reset'))
    if callers:
        for name in ('Receive','Duplex'):
            info=json.loads(read(name))
            rows=info['rows']
            [i]=[i for i,r in enumerate(rows) if r['symbol']=='Wire::Boolean MayPublish(Int32, Int64)']
            block=rows[i-5:i+5]
            if ([r['name'] for r in block]!=['ldarg.0','ldfld','ldarg.0','ldfld','callvirt','call',
                                              'brtrue.s','ldstr','newobj','throw']
                or block[6]['targets']!=[rows[i+5]['start']]
                or not re.fullmatch(r'Wire\+<'+name+r'>d__\d+::Int32 <status>5__\d+',block[1]['symbol'])
                or not re.fullmatch(r'Wire\+<'+name+r'>d__\d+::BodyBuffer <stage>5__\d+',block[3]['symbol'])
                or block[4]['symbol']!='BodyBuffer::Int64 get_Length()'
                or block[8]['symbol']!='System.IO.InvalidDataException::Void .ctor(System.String)'):
                raise ValueError(name+' changed publication guard')
            if any(block[0]['start']<t<block[-1]['end'] for r in rows for t in r['targets']):
                raise ValueError('branch into guard')
            print(name,'CIL guard',block[0]['start'],block[-1]['end'],hashlib.sha256(bytes.fromhex(info['bytes'])).hexdigest())
    return list(data)

def ir(folder):
    modules={f:f.read_text() for f in Path(folder).glob('*.ll')}
    symbol,defs=definitions(modules,'may_publish')
    target=number(defs[0],r'icmp ne i64 %r_1, (\d+)')
    empty=number(defs[0],r'icmp eq i64 %r_4, (\d+)')
    for body in defs: compare('may_publish',body,{'TARGET':target,'EMPTY':empty})
    sites=[]
    for text in modules.values():
        for raw in re.findall(r'^define [^\n]*\n.*?^}\n',text,re.M|re.S):
            call='call fastcc i1 @blood$wire_wire.may_publish$'+symbol
            if call not in raw: continue
            name=re.search(r'@blood\$wire_wire\.(read_once|exchanges|refused_switch)_',raw)
            if not name or raw.count(call)!=1: raise ValueError('unexpected caller')
            expected='%arg_2' if name[1]=='read_once' else r'%slot_\d+'
            pattern=(r'  (%r_\d+) = load i64, ptr %slot_\d+, align 8\n'
                     r'  (%r_\d+) = call fastcc i64 @blood\$std\.bytes\.Bytes\.len\$[0-9a-f]{32}\(ptr '+expected+r'\)\n'
                     r'  (%r_\d+) = '+re.escape(call)+r'\(i64 \1, i64 \2\)\n'
                     r'  (%r_\d+) = xor i1 \3, true\n  br i1 \4, label %bb_\d+, label %bb_\d+')
            if not re.search(pattern,raw): raise ValueError(name[1]+' changed operands')
            sites.append(name[1])
            print(name[1],'IR operand fragment',hashlib.sha256(raw.encode()).hexdigest())
    if sorted(sites)!=['exchanges','read_once','refused_switch']: raise ValueError(sites)
    return target,empty

def translate(src):
    start='#[total]\npub fn publish(status: usize, size: usize) -> u8\n'
    if src.count(start)!=1: raise ValueError('publication signature')
    clauses=[]
    for line in src.split(start)[1].split('\n{',1)[0].splitlines():
        clause=re.fullmatch(r'    ensures \{ (.+) \}',line)
        if not clause: raise ValueError(line)
        for atom in clause[1].split(' → '):
            if not re.fullmatch(r'(?:status|size|result|\d+) (?:≡|<) (?:status|size|result|\d+)',atom):
                raise ValueError(atom)
        clauses.append('('+clause[1].replace('≡','=')+')')
    return 'def resetSpec (status size result : Nat) : Prop :=\n  '+' ∧\n  '.join(clauses)+'\n'

def extract(ir_dir,dest):
    code=cil(ROOT/'src/csharp')
    target,zero=ir(ir_dir)
    print('MayPublish CIL',code,'Blood constants',target,zero)
    text=translate((ROOT/'src/rattle/reset/src/lib.rt').read_text())
    text+=f'def resetIL : List Nat := {code}\ndef bloodTarget : Nat := {target}\ndef bloodEmpty : Nat := {zero}\n'
    dest.write_text(text)
