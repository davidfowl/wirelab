"""Extract the two Session call sites and RequestLine EOF translation."""
import json,re,subprocess
from pathlib import Path

def extract(inspect,dll,target):
    def read(*args):
        return json.loads(subprocess.check_output(['dotnet',str(inspect),*args,str(dll)]))
    session=read()
    line=read('RequestLine')
    args=[]
    rows=session['rows']
    outer=max(session['filters'],key=lambda r:r['TryLength'])
    for i,r in enumerate(rows):
        if r['symbol']!='Wire::System.Threading.Tasks.ValueTask`1[System.ReadOnlyMemory`1[System.Byte]] RequestLine(Boolean)': continue
        prev=rows[i-1]
        if not (r['name']=='call' and prev['name'] in ('ldc.i4.0','ldc.i4.1') and
                prev['end']==r['start'] and outer['TryOffset']<=prev['start']<outer['FilterOffset'] and
                not any(r['start'] in x['targets'] for x in rows)):
            raise ValueError('unexpected request head caller')
        args.append(bytes.fromhex(session['bytes'])[prev['start']])
    start,field=args
    code=bytes.fromhex(line['bytes'])
    bypc={r['start']:r for r in line['rows']}
    def token(pc,symbol):
        r=bypc[pc]
        if r['symbol']!=symbol or r['end']!=pc+5: raise ValueError((pc,symbol))
        return list(code[pc+1:pc+5])
    if not re.fullmatch(r'Wire\+<RequestLine>d__\d+::Boolean first',bypc[22]['symbol']):
        raise ValueError('wrong guard')
    if bypc[27]['targets']!=[124] or bypc[124]['name']!='nop': raise ValueError('wrong prefetch branch')
    token(30,'Wire::System.Threading.Tasks.ValueTask Fill()')
    token(119,'System.Runtime.CompilerServices.ValueTaskAwaiter::Void GetResult()')
    token(130,'Wire::System.Threading.Tasks.ValueTask`1[System.ReadOnlyMemory`1[System.Byte]] LineBytes()')
    token(219,'System.Runtime.CompilerServices.ValueTaskAwaiter`1[System.ReadOnlyMemory`1[System.Byte]]::System.ReadOnlyMemory`1[System.Byte] GetResult()')
    if line['catches']!=[
        dict(TryOffset=125,TryLength=102,HandlerOffset=227,HandlerLength=15,type='System.IO.EndOfStreamException'),
        dict(TryOffset=14,TryLength=228,HandlerOffset=242,HandlerLength=25,type='System.Exception')]:
        raise ValueError('EOF region changed')
    values=dict(startArg=start,fieldArg=field,guard=list(code[21:29]),firstToken=list(code[23:27]),
        handler=list(code[227:242]),reason=token(229,'Incomplete request head'),
        constructor=token(236,'System.IO.InvalidDataException::Void .ctor(System.String, System.Exception)'))
    print('Session literals',args,'prefetch outside EOF region, line await inside')
    with Path(target).open('w') as f:
        print('namespace HeadBytes',file=f)
        for k,v in values.items():
            print('def',k,':','Nat' if isinstance(v,int) else 'List Nat',':=',v,file=f)
        print('end HeadBytes',file=f)
