"""Project the local grant-to-upload_reply operand path in emitted Blood IR."""
from pathlib import Path
import hashlib,re
from verification.blood_grant import definitions

def project(folder):
    modules={p:p.read_text() for p in Path(folder).glob('*.ll')}
    gate,_=definitions(modules,'gate')
    bodies={}
    for text in modules.values():
        for m in re.finditer(r'^define (?:internal|hidden) fastcc void (@blood\$wire_wire\.(upload(?:_reply)?)_[a-f0-9]+\$[a-f0-9]{32})\([^\n]*\n.*?^}',text,re.S|re.M):
            if m[2] in bodies: raise ValueError('Duplicate upload caller')
            bodies[m[2]]=(m[1],m[0])
    reply=bodies['upload_reply'][0]
    out=[]
    # Pin both operands of each gate and both final arguments of the
    # granted call. Status, saved count and deadline are all i64.
    for name,slots,regs in [('upload','15|20|24','223|224|225|227|228|233|234|236|237|247|248|502|503'),
                            ('upload_reply','4|6|8|10|11','0|4|5|9|10|11|12|102|103|104|106|135')]:
        out.append(name)
        body=bodies[name][1]
        block=None
        for line in body.splitlines():
            if re.match(r'^\w+:$',line): block=line
            if not re.search(r'%(?:slot_(?:'+slots+r')|r_(?:'+regs+r'))\b|@blood\$wire_wire\.(?:gate\$|upload_reply_)|%arg_4\b',line):continue
            if line.startswith('define '):
                if 'i64 noundef %arg_4, i64 noundef %arg_5)' not in line: raise ValueError('reply signature')
                continue
            if block is None: raise ValueError('No block')
            cleaned=line.replace(reply+'(','@reply(').replace('@blood$wire_wire.gate$'+gate+'(','@gate(')
            out.append(block+' '+cleaned.strip())
    return '\n'.join(out)+'\n'

def saved_count(text):
    expected=Path(__file__).with_name('ir').joinpath('count.template').read_text()
    reset=expected.replace('i64 %r_502, i64 %r_503)','i64 0, i64 %r_503)')
    reset=re.sub(r'^.*%r_502 = load .*\n','',reset,flags=re.M)
    if text == expected: return True
    if text == reset: return False
    raise ValueError('Unexpected upload count operand path')

def extract(folder,dest):
    text=project(folder)
    saved=saved_count(text)
    print('Grant count argument', 'saved' if saved else 'zero',hashlib.sha256(text.encode()).hexdigest())
    Path(dest).write_text('def savedCount : Bool := '+('true' if saved else 'false')+'\n')
