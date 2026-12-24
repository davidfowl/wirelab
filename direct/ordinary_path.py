"""Snapshot the guard immediately after Status returns in Head.MoveNext."""
from pathlib import Path
import json,re,subprocess,sys
INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(assembly,path):
    data=json.loads(subprocess.check_output(['dotnet',str(INSPECT),'ordinary',str(assembly)]))
    rows={r['start']:r for r in data['rows']}
    raw=bytes.fromhex(data['bytes'])
    [start]=[r['end'] for r in rows.values() if r['symbol']=='Wire::Int32 Status(System.String)']
    if not re.fullmatch(r'Wire\+<Head>d__\d+::Int32 <status>5__\d+',rows[start]['symbol'] or ''):
        raise ValueError('Wrong status field')
    if (rows[start+15]['symbol']!='Unexpected switch' or
        rows[start+20]['symbol']!='System.IO.InvalidDataException::Void .ctor(System.String)'):
        raise ValueError('Unexpected refusal')
    end=start+26
    bypass=[p for p in data['roots'] if start<=p<end]
    bypass.extend(t for r in rows.values() for t in r['targets'] if start<=t<end)
    values=dict(code=list(raw[start:end]),status=list(raw[start+1:start+5]),
                constant=raw[start+12],message=list(raw[start+16:start+20]),
                error=list(raw[start+21:start+25]),bypass=bypass)
    with path.open('w') as f:
        print('namespace OrdinaryBytes',file=f)
        for k,v in values.items():
            ty='Nat' if isinstance(v,int) else 'List Nat'
            print(f'def {k} : {ty} := {v}',file=f)
        print('end OrdinaryBytes',file=f)
    print('Head.MoveNext status store',start,'guard constant',values['constant'],'throw',end-1)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
