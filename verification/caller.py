"""Extract the actual .NET async caller and its normal-flow predecessor cut."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(assembly,output):
    info=json.loads(subprocess.check_output(['dotnet',str(INSPECT),str(assembly)]))
    raw=bytes.fromhex(info['bytes'])
    rows={r['start']:r for r in info['rows']}
    lookup=info['lookup'].to_bytes(4,'little')
    ctor=info['rejection'].to_bytes(4,'little')
    [start]=[p for p,r in rows.items() if r['name']=='call' and raw[p+1:p+5]==lookup]
    [literal]=[r for r in rows.values() if r['name']=='ldstr' and r['symbol']=='HTTP/1.1 100 Continue\r\n\r\n']
    write=literal['end']
    if rows[write]['symbol']!='Wire::System.Threading.Tasks.ValueTask Write(System.String)':
        raise ValueError("Unexpected Continue call")
    # Every handler, filter and state-machine invocation starts outside the
    # protected region. The switch's resume targets are ordinary CFG edges.
    roots=set(info['roots'])
    edges=set()
    for pc,r in rows.items():
        if r['flow'] not in ('Next','Call','Branch','Cond_Branch','Throw','Return','Meta'):
            raise ValueError(r)
        if r['name'] in ('jmp','calli'): raise ValueError(r)
        if r['flow'] not in ('Throw','Return','Branch'):
            edges.add((pc,r['end']))
        for dst in r['targets']: edges.add((pc,dst))
    if any(dst not in rows for _,dst in edges) or not roots <= rows.keys():
        raise ValueError("Invalid branch target")
    branch=start+9
    after=start+19
    code=list(raw[start:after])
    # Walk backwards from the specific write. Only the zero branch is a cut.
    region={write}
    while True:
        new={s for s,t in edges if t in region and s>=after and (s,t)!=(branch,after)}
        if new<=region: break
        region.update(new)
    cut=sorted((s,t) for s,t in edges if t in region and s not in region)
    [finish]=[p for p,r in rows.items() if r['symbol']=='Wire+TransferChain::Transfer Finish()']
    [select]=[r for r in rows.values() if r['symbol']=='Policy::Mode Select(Role, Transfer, Length)']
    store=rows[select['end']]
    [address]=[r for r in rows.values() if r['end']==finish]
    if store['name']!='stfld' or address['name']!='ldflda':
        raise ValueError('Unexpected classified input storage')
    [getter]={raw[p+1:p+5] for p,r in rows.items() if
              r['symbol']=='Wire+TransferChain::Boolean get_Unsupported()' and r['name']=='call'}
    prep=start-20
    # No jump may bypass the load or replace the checked local on the way
    # to the conditional branch. Include synthetic handler entry points.
    interior=[p for p in roots if prep<p<after]
    interior.extend(t for s,t in edges if prep<t<after and not prep<=s<after)
    print("Session.MoveNext",hashlib.sha256(raw).hexdigest(),"lookup",start,"branch",branch,
          "continuation",after,"100 write",write,"region",len(region),"incoming",cut)
    # Keep even broken byte sequences for the Lean negative control.
    preds=[(t,sorted(s for s,d in edges if d==t)) for t in sorted(region)]
    values=dict(inputs=list(raw[prep:start]),modeField=list(raw[store['start']+1:store['end']]),
                chainField=list(raw[address['start']+1:finish]),getter=list(getter),block=code,lookupToken=list(lookup),constructor=list(ctor),
                start=start,writeSite=write,interior=sorted(interior),
                )
    with Path(output).open('w') as f:
        print('namespace CallerBytes',file=f)
        for name,value in values.items():
            ty='Nat' if isinstance(value,int) else 'List Nat'
            print(f'def {name} : {ty} := {value}',file=f)
        print(f'def roots : List Nat := {sorted(roots)}',file=f)
        print(f'def preds : List (Nat × List Nat) := {preds}',file=f)
        print('end CallerBytes',file=f)

    # Exactly the graph inputs to CallerIL.mustCross. Metadata tokens and
    # table contents are assembly-specific and outside this comparison.
    return start, write, sorted(interior), sorted(roots), preds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assembly", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--library", type=Path, help="compare the public library's Continue control flow")
    args = parser.parse_args()
    direct = extract(args.assembly, args.output)
    if args.library:
        public = extract(args.library, args.output.with_name("LibraryCallerBytes.lean"))
        if public != direct:
            raise ValueError("Control flow differs. Check CallerIL.mustCross separately for this library.")
        print("Identical Continue gate, write site, roots and predecessor evidence in both assemblies.")
