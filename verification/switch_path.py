"""Export the actual 101 test, both role fields, and the Boolean getter."""
from pathlib import Path
import json,subprocess,sys
if __package__: from .body import Body, INSPECT, write
else: from body import Body, INSPECT, write

STATUS, SLOT, CONNECT = 'System.Int32 status', 'Wire+Negotiation negotiation', 'System.Boolean connect'

def selector(body):
    """The 101 test in AcceptSwitch. Success is the ret at its end."""
    [call]=[i for i,r in enumerate(body.rows) if (r['symbol'] or '').startswith('Wire+Negotiation::Boolean get_')]
    getter,field=body.rows[call]['symbol'],body.rows[call+3]['symbol']
    if body.writes(CONNECT): raise ValueError('Unexpected update of connect')
    return body.match(call-6,f'''
        ldarg {CONNECT}
        brtrue.s
        ldloc {STATUS}
        ldc 101
        *
        ldloca {SLOT}
        call {getter}
        brfalse.s
        ldloc {SLOT}
        ldfld {field}
        brfalse.s
        ret''')

def extract(assembly,path):
    body=Body(assembly,'switch')
    block=selector(body)
    start,end=block[0]['start'],block[-1]['end']
    def token(k): return list(body.data[k].to_bytes(4,'little'))
    write(path,'SwitchBytes',dict(
        code=body.code(start,end),getter=list(bytes.fromhex(body.data['getter'])),
        connect=body.slot(CONNECT),status=body.slot(STATUS),slot=body.slot(SLOT),
        selected=token('selected'),protocols=token('slot'),nominated=token('nominated')))
    print('AcceptSwitch',start,'call',block[6]['start'],block[6]['symbol'],'fallthrough',end,'success',end-1)


def library_inputs(assembly, path):
    table = json.loads(subprocess.check_output(["dotnet", INSPECT, "upgrade-table", assembly]))
    with (path / "UpgradeBytes.lean").open("w") as out:
        print("namespace UpgradeBytes", file=out)
        for field in ("code", "token"):
            print(f"def {field} : List Nat := {list(bytes.fromhex(table[field]))}", file=out)
        print(f"def cells : List Nat := {table['cells']}\nend UpgradeBytes", file=out)
    extract(assembly, path / "SwitchBytes.lean")


if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
