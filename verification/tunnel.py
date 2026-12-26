"""Extract the normal-flow predecessor region for the sole 403 in Session."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from verification.body import Body,write

HOST='System.String host'
INVALID='System.IO.InvalidDataException::Void .ctor()'

def extract(assembly,output):
    body=Body(assembly)
    raw,roots=body.raw,body.roots
    rows={r['start']:r for r in body.rows}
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
    # A missing Host is refused unless the request is HTTP/1.0, which
    # continues with an empty one. Both sides meet after this block.
    # Lean checks the branch directions, so either polarity is exported.
    found=[]
    for i in body.writes(HOST):
        try: found.append(body.match(i-7,f'''
            ldloc {HOST}
            *
            ldloc System.Boolean legacy
            *
            newobj {INVALID}
            throw
            ldstr
            stloc {HOST}'''))
        except ValueError: pass
    [block]=found
    guard,after=block[0]['start'],block[-1]['end']
    [site]=[p for p,r in rows.items() if r['name']=='ldc.i4' and int.from_bytes(raw[p+1:r['end']],'little')==403]
    if rows[site+5]['name']!='newobj' or rows[site+10]['name']!='throw':
        raise ValueError('Unexpected gate layout')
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
    values=dict(guard=guard,after=after,site=site,check=list(raw[guard:after]),refuse=list(raw[site:site+11]),
                host=body.slot(HOST),legacy=body.slot('System.Boolean legacy'),
                invalid=body.token(body.by_pc[guard]+4,INVALID),
                reject=list(body.data['rejection'].to_bytes(4,'little')),roots=sorted(roots),
                interior=bypass(guard,after)+bypass(site,site+11),preds=preds)
    write(output,'TunnelBytes',values)
    print('Session Host block',guard,after,'403 throw',site+10,'region',len(region),
          'incoming',sorted((s,t) for s,t in edges if t in region and s not in region))
