"""Resolve the Session EOF filter, nested handler and response selection."""
from pathlib import Path
import json,subprocess,sys,re
if __package__: from .dispatch_path import INSPECT
else: from dispatch_path import INSPECT

def extract(assembly,path):
    d=json.loads(subprocess.check_output(['dotnet',str(INSPECT),str(assembly)]))
    rows={r['start']:r for r in d['rows']}
    raw=bytes.fromhex(d['bytes'])
    def find(symbol):
        [pc]=[p for p,r in rows.items() if r['symbol']==symbol]
        return pc
    def token(pc,symbol):
        if rows[pc]['symbol']!=symbol or rows[pc]['end']!=pc+5: raise ValueError((pc,symbol))
        return list(raw[pc+1:pc+5])
    def field(desc):
        [v]={raw[p+1:r['end']] for p,r in rows.items()
             if re.fullmatch(r'Wire\+<Session>d__\d+::'+desc,r['symbol'] or '')}
        if len(v)!=4: raise ValueError(desc)
        return list(v)
    a,b=sorted(d['filters'],key=lambda c:c['FilterOffset'])
    i,j=a['FilterOffset'],a['HandlerOffset']
    k,l=b['FilterOffset'],b['HandlerOffset']
    end=j+a['HandlerLength']
    pump=find('Wire::System.Threading.Tasks.Task`1[Wire+Trailer[]] Pump(Mode, Int32, BodyBuffer, System.IO.Stream)')
    result=find('System.Runtime.CompilerServices.TaskAwaiter`1[Wire+Trailer[]]::Trailer[] GetResult()')
    # Bind both skip targets by instruction identity. Async state-machine
    # growth can widen the jump past the await without changing the filter.
    [exit_pc] = rows[l+32]['targets']
    [clear_pc] = rows[l+21]['targets']
    if not (b['TryOffset']<a['TryOffset']<=pump<result<i<j<end<=k<l and
            i==a['TryOffset']+a['TryLength'] and k==b['TryOffset']+b['TryLength'] and
            l==k+64 and b['HandlerLength']==10 and l+90 < exit_pc < l+256 and
            rows[exit_pc]['name'] in ('leave.s','leave') and rows[exit_pc]['end']==clear_pc and
            rows[clear_pc]['name']=='ldarg.0' and rows[clear_pc+1]['name']=='ldnull' and
            rows[clear_pc+2]['name']=='stfld' and rows[clear_pc+2]['symbol']==rows[k+24]['symbol']):
        raise ValueError('Unexpected exception regions')
    print('Session pump',pump,'GetResult',result,'inner region',a,'outer region',b)
    # Local numbering follows compiler allocation. Bind only the typed
    # stores here. Lean checks the opcodes, all reloads and branch targets.
    def store(pc, expected):
        if rows[pc]['name'] != 'stloc.s' or rows[pc]['end'] != pc + 2:
            raise ValueError('Unexpected store for ' + expected)
        slot = raw[pc+1]
        if d['locals'][slot] != expected:
            raise ValueError('Wrong local type for ' + expected)
        return slot
    slots = dict(eofLocal=store(i+12, 'System.IO.EndOfStreamException'),
                 exceptionLocal=store(k+12, 'System.Exception'),
                 selectorLocal=store(k+80, 'System.Int32'),
                 rejectionLocal=store(k+113, 'Wire+Rejection'))
    selector=rows[l+3]
    if selector['name']!='stfld' or not re.fullmatch(r'Wire\+<Session>d__\d+::Int32 <>7__wrap\d+',selector['symbol']):
        raise ValueError('Unexpected selector field')
    values=dict(skipWrite=exit_pc-(l+37),skipHandler=clear_pc-(l+26),inner=list(raw[i:end]),outer=list(raw[k:l+90]),
        eof=token(i,'System.IO.EndOfStreamException'),
        committed=field(r'Boolean <committed>5__\d+'),
        text=token(j+1,'Incomplete request body'),
        ctor=token(j+8,'System.IO.InvalidDataException::Void .ctor(System.String, System.Exception)'),
        exception=token(k,'System.Exception'),ex=field(r'System.Exception <ex>5__\d+'),
        invalid=token(k+35,'System.IO.InvalidDataException'),reject=token(k+48,'Wire+Rejection'),
        flag=token(l+3,selector['symbol']),status=token(l+64,'Wire+Rejection::Int32 get_Status()'),
        start=token(l+70,'Wire::System.String Start(Int32, Boolean)'),
        empty=token(l+75,'Content-Length: 0\r\n\r\n'),
        concat=token(l+80,'System.String::System.String Concat(System.String, System.String)'),
        write=token(l+85,'Wire::System.Threading.Tasks.ValueTask Write(System.String)'))
    with path.open('w') as f:
        print('namespace EOFBytes',file=f)
        for name,v in slots.items(): print(f'def {name} : Nat := {v}',file=f)
        for name,v in values.items():
            ty='Nat' if isinstance(v,int) else 'List Nat'
            print(f'def {name} : {ty} := {v}',file=f)
        print('end EOFBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
