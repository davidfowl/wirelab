"""Export the actual 101 test, both role fields, and the Boolean getter."""
from pathlib import Path
import json,re,subprocess,sys

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(assembly,path):
    data=json.loads(subprocess.check_output(['dotnet',str(INSPECT),'switch',str(assembly)]))
    rows={r['start']:r for r in data['rows']}
    raw=bytes.fromhex(data['bytes'])
    def token(k): return list(data[k].to_bytes(4,'little'))
    def field(p,pattern):
        if not re.fullmatch(r'Wire\+<AcceptSwitch>d__\d+::'+pattern,rows[p]['symbol'] or ''):
            raise ValueError('Unexpected state machine field')
        return list(raw[p+1:p+5])
    [call]=[p for p,r in rows.items() if (r['symbol'] or '').startswith('Wire+Negotiation::Boolean get_')]
    start=call-24
    end=start+46
    [success]=rows[end-2]['targets']
    if [rows[p]['name'] for p in rows if p>=success]!=[
            'ldarg.0','ldc.i4.s','stfld','ldarg.0','ldflda','call','ret'] or (
            rows[success+14]['symbol']!='System.Runtime.CompilerServices.AsyncTaskMethodBuilder::Void SetResult()'):
        raise ValueError('Unexpected SetResult epilogue')
    bypass=[p for p in data['roots'] if start<p<end]
    bypass.extend(t for r in rows.values() for t in r['targets'] if start<t<end)
    values=dict(code=list(raw[start:end]),getter=list(bytes.fromhex(data['getter'])),
                connect=field(start+1,'Boolean connect'),status=field(start+9,r'Int32 <status>5__\d+'),
                slot=field(start+19,r'Negotiation <negotiation>5__\d+'),
                selected=token('selected'),protocols=token('slot'),nominated=token('nominated'),
                distance=success-end,bypass=bypass)
    if not 0<=success-end<=127: raise ValueError('Expected a short forward leave')
    with path.open('w') as f:
        print('namespace SwitchBytes',file=f)
        for k,v in values.items():
            ty='Nat' if isinstance(v,int) else 'List Nat'
            print(f'def {k} : {ty} := {v}',file=f)
        print('end SwitchBytes',file=f)
    print('AcceptSwitch.MoveNext',start,'call',call,rows[call]['symbol'],'fallthrough',end,'success',success)



def library_inputs(assembly, path):
    table = json.loads(subprocess.check_output(["dotnet", INSPECT, "upgrade-table", assembly]))
    with (path / "UpgradeBytes.lean").open("w") as out:
        print("namespace UpgradeBytes", file=out)
        for field in ("code", "token"):
            print(f"def {field} : List Nat := {list(bytes.fromhex(table[field]))}", file=out)
        print(f"def cells : List Nat := {table['cells']}\nend UpgradeBytes", file=out)
    extract(assembly, path / "SwitchBytes.lean")


if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
