"""Extract the normal-flow predecessor region for the sole 403 in Session.MoveNext."""
from pathlib import Path
import json,re,subprocess

INSPECT=Path(__file__).resolve().parent/'inspect/bin/Release/net11.0/Inspect.dll'

def extract(assembly,output):
    info=json.loads(subprocess.check_output(['dotnet',str(INSPECT),str(assembly)]))
    raw=bytes.fromhex(info['bytes'])
    rows={r['start']:r for r in info['rows']}
    roots=set(info['roots'])
    edges=set()
    for p,r in rows.items():
        flow=r['flow']
        if flow not in ('Next','Call','Branch','Cond_Branch','Throw','Return','Meta') or r['name'] in ('jmp','calli'):
            raise ValueError('Unsupported flow')
        if flow not in ('Throw','Return','Branch'):
            edges.add((p,r['end']))
        edges.update((p,t) for t in r['targets'])
    if not roots<=rows.keys() or any(t not in rows for _,t in edges):
        raise ValueError('Invalid target')
    [guard]=[p-1 for p,r in rows.items() if r['name']=='ldfld'
             and re.fullmatch(r'Wire\+<Session>d__\d+::System.String <host>5__\d+',r['symbol'])
             and rows[r['end']]['name']=='brtrue.s'
             and rows[r['end']+2]['symbol']=='System.IO.InvalidDataException::Void .ctor()']
    [site]=[p for p,r in rows.items() if r['name']=='ldc.i4' and int.from_bytes(raw[p+1:r['end']],'little')==403]
    if rows[guard]['name']!='ldarg.0' or rows[site+5]['name']!='newobj' or rows[site+10]['name']!='throw':
        raise ValueError('Unexpected gate layout')
    after=guard+14
    region={site+10}
    while True:
        incoming={s for s,t in edges if t in region and s>=after}
        if incoming<=region: break
        region.update(incoming)
    # Each interior instruction is reachable only from the preceding one.
    def bypass(lo,end):
        return sorted({t for s,t in edges if lo<t<end and not lo<=s<end}
                      |{p for p in roots if lo<p<end})
    preds=[(t,sorted(s for s,d in edges if d==t)) for t in sorted(region)]
    values=dict(guard=guard,site=site,check=list(raw[guard:after]),refuse=list(raw[site:site+11]),
                host=list(raw[guard+2:guard+6]),invalid=list(raw[guard+9:guard+13]),
                reject=list(info['rejection'].to_bytes(4,'little')),roots=sorted(roots),
                interior=bypass(guard,after)+bypass(site,site+11))
    with output.open('w') as f:
        print('namespace TunnelBytes',file=f)
        for name,value in values.items():
            ty='Nat' if isinstance(value,int) else 'List Nat'
            print(f'def {name} : {ty} := {value}',file=f)
        print(f'def preds : List (Nat × List Nat) := {preds}',file=f)
        print('end TunnelBytes',file=f)
    print('MoveNext Host branch',guard+6,'403 throw',site+10,'region',len(region),
          'incoming',sorted((s,t) for s,t in edges if t in region and s not in region))
