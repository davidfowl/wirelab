"""Identify the status test guarding return from the ordinary head reader."""
from pathlib import Path
import sys
if __package__: from .dispatch_path import Machine
else: from dispatch_path import Machine

def extract(assembly,path):
    m=Machine(assembly,'Head')
    site=m.find('Interim close')
    start=site-26
    guard=m.fragment(start,site+11)
    field=m.rows[site-7]['symbol']
    if field not in ('Wire+Negotiation::Boolean Closing','Wire+Negotiation::Boolean Nominated'):
        raise ValueError(field)
    values=dict(guard=guard,status=m.field(r'Int32 <status>5__\d+'),
                options=m.field(r'Negotiation <negotiation>5__\d+'),
                field=m.operand(site-7,field),message=m.operand(site,'Interim close'),
                error=m.operand(site+5,'System.IO.InvalidDataException::Void .ctor(System.String)'),
                **m.flags)
    print('Head.MoveNext interim test',start,field,'throw',site+10)
    with path.open('w') as f:
        print('namespace CloseBytes',file=f)
        for k,v in values.items(): print(f'def {k} : List Nat := {v}',file=f)
        print('end CloseBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
