"""Extract normal-path CIL fragments that select GET or HEAD."""
from pathlib import Path
import json,re,subprocess,sys

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

class Machine:
    def __init__(self,assembly,name):
        self.name=name
        d=json.loads(subprocess.check_output(['dotnet',str(INSPECT),'ordinary' if name=='Head' else name,str(assembly)]))
        self.flags={k:list(d[k].to_bytes(4,'little')) for k in ('closing','nomination')}
        self.rows={r['start']:r for r in d['rows']}
        self.locals=d.get('locals', [])
        self.raw=bytes.fromhex(d['bytes'])
        self.roots=set(d['roots'])
        self.targets=self.roots | {t for r in d['rows'] for t in r['targets']}

    def find(self,symbol):
        [pc]=[p for p,r in self.rows.items() if r['symbol']==symbol]
        return pc

    def field(self,desc):
        pattern=r'Wire\+<'+self.name+r'>d__\d+::'+desc
        [token]={self.raw[p+1:r['end']] for p,r in self.rows.items()
                 if r['name'] in ('ldfld','stfld','ldflda') and re.fullmatch(pattern,r['symbol'] or '')}
        if len(token)!=4: raise ValueError(desc)
        return list(token)

    def operand(self,pc,symbol):
        row=self.rows[pc]
        if row['end']!=pc+5 or row['symbol']!=symbol: raise ValueError((pc,symbol,row))
        return list(self.raw[pc+1:pc+5])

    def fragment(self,start,end):
        if start not in self.rows or end not in self.rows: raise ValueError('Unaligned fragment')
        if any(start<t<end for t in self.targets): raise ValueError('Interior control-flow entry')
        print(self.name,start,end,'bytes',end-start)
        return list(self.raw[start:end])

def extract(assembly,path):
    e,s,r=(Machine(assembly,n) for n in ('Exchange','Send','Receive'))
    send='Wire::System.Threading.Tasks.Task Send(System.String, Int32)'
    recv='Wire::System.Threading.Tasks.Task`1[System.Boolean] Receive(System.String, Boolean, System.IO.Stream)'
    head='Wire::System.Threading.Tasks.Task`1[System.ValueTuple`4[System.Int32,Mode,System.Int64,System.Boolean]] Head(Boolean)'
    write='Wire::System.Threading.Tasks.ValueTask Write(System.String)'
    done='System.Runtime.CompilerServices.TaskAwaiter`1[System.Boolean]::Boolean GetResult()'
    eq='System.String::Boolean op_Equality(System.String, System.String)'
    fmt='System.Runtime.CompilerServices.DefaultInterpolatedStringHandler::'
    a,b,c,d,g=e.find(send),e.find(recv),r.find(head),s.find(write),e.find(done)
    # Anchor on the receiver load even when a mutation lengthens the index expression.
    start=max(p for p,row in e.rows.items() if p<b and row['name']=='ldfld' and
              re.fullmatch(r'Wire\+<Exchange>d__\d+::Wire <wire>5__\d+',row['symbol'] or ''))-1
    literal=r.rows[c-10]['symbol']
    if literal not in ('GET','HEAD'): raise ValueError(literal)
    def stores(desc):
        symbol=r'Wire\+<Exchange>d__\d+::Int32 <'+desc+r'>5__\d+'
        return [pc for pc,row in e.rows.items() if row['name'] in ('stfld','ldflda')
                and re.fullmatch(symbol,row['symbol'] or '')]
    initial,retire=stores('index')
    restart,issue=stores('issued')
    if retire!=g+16 or issue!=a-23: raise ValueError('Unexpected counter writes')
    values=dict(
        startIndex=e.fragment(initial-2,initial+5),restart=e.fragment(restart-7,restart+5),
        issue=e.fragment(a-40,a+5),selectCall=e.fragment(start,b+5),
        advance=e.fragment(g-2,g+21),readCall=r.fragment(c-17,c+5),
        writeCall=s.fragment(d-67,d+5),
        methods=e.field(r'System.String\[\] methods'),issued=e.field(r'Int32 <issued>5__\d+'),
        front=e.field(r'Int32 <index>5__\d+'),wire=e.field(r'Wire <wire>5__\d+'),
        live=e.field('Boolean live'),output=e.field(r'System.IO.Stream output'),
        send=e.operand(a,send),receive=e.operand(b,recv),done=e.operand(g,done),
        readMethod=r.field('System.String method'),equals=r.operand(c-5,eq),
        head=r.operand(c,head),literal=r.operand(c-10,literal),isHead=literal=='HEAD',
        sendMethod=s.field('System.String method'),number=s.field('Int32 index'),
        ctor=s.operand(d-63,fmt+'Void .ctor(Int32, Int32)'),
        verb=s.operand(d-49,fmt+'Void AppendFormatted(System.String)'),
        slash=s.operand(d-42,' /'),append=s.operand(d-37,fmt+'Void AppendLiteral(System.String)'),
        digits=s.operand(d-24,fmt+'Void AppendFormatted[Int32](Int32)'),
        ending=s.operand(d-17,' HTTP/1.1\r\nHost: 127.0.0.1:18093\r\n\r\n'),
        finish=s.operand(d-5,fmt+'System.String ToStringAndClear()'),write=s.operand(d,write))
    print('Head argument compares with',literal)
    with path.open('w') as f:
        print('namespace DispatchBytes',file=f)
        for k,v in values.items():
            if isinstance(v,bool): print(f'def {k} : Bool := {str(v).lower()}',file=f)
            else: print(f'def {k} : List Nat := {v}',file=f)
        print('end DispatchBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
