"""Trace the sole empty flag from the ordinary status check to Policy.Select."""
from pathlib import Path
import re,sys
if __package__: from .dispatch_path import Machine
else: from dispatch_path import Machine

def extract(assembly,path):
    m=Machine(assembly,'Head')
    call='Policy::Mode Select(Role, Transfer, Length)'
    select=m.find(call)
    [store]=[p for p,r in m.rows.items() if r['name'] in ('stfld','ldflda') and
             re.fullmatch(r'Wire\+<Head>d__\d+::Boolean <empty>5__\d+',r['symbol'] or '')]
    start=store-54
    if start!=m.find('Unexpected switch')+11: raise ValueError('Unexpected status guard')
    def region(lo,hi):
        if lo not in m.rows or hi not in m.rows: raise ValueError('Unaligned block')
        for pc,r in m.rows.items():
            if not lo<=pc<hi and any(lo<t<hi for t in r['targets']):
                raise ValueError('Exterior jump into block')
        if any(lo<pc<hi for pc in m.roots): raise ValueError('Interior handler')
        return list(m.raw[lo:hi])
    values=dict(choose=region(start,store+5),invoke=region(select-26,select+5),
                headOnly=m.field('Boolean headOnly'),status=m.field(r'Int32 <status>5__\d+'),
                emptySlot=m.field(r'Boolean <empty>5__\d+'),lengthSlot=m.field(r'System.String <length>5__\d+'),
                policy=m.operand(select,call),noContent=m.raw[start+29],lastCode=m.raw[start+42])
    print('Head.MoveNext flag',start,'store',store,'status comparisons',values['noContent'],256+values['lastCode'],'Select',select)
    with path.open('w') as f:
        print('namespace ReaderBytes',file=f)
        for k,v in values.items():
            ty='Nat' if isinstance(v,int) else 'List Nat'
            print(f'def {k} : {ty} := {v}',file=f)
        print('end ReaderBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
