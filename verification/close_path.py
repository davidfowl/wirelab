"""Identify the status test guarding return from the ordinary head reader."""
from pathlib import Path
import sys
if __package__: from .body import Body, write
else: from body import Body, write

STATUS = 'System.Int32 status'
OPTIONS = 'Wire+Negotiation negotiation'
ERROR = 'System.IO.InvalidDataException::Void .ctor(System.String)'

def extract(assembly,path):
    head=Body(assembly,'ordinary')
    site=head.only('Interim close')
    field=head.rows[site-2]['symbol']
    if field not in ('Wire+Negotiation::Boolean Closing','Wire+Negotiation::Boolean Nominated'):
        raise ValueError(field)
    block=head.match(site-6,f'''
        ldloc {STATUS}
        ldc 200
        bge.s
        ldloc {OPTIONS}
        ldfld {field}
        brfalse.s
        ldstr Interim close
        newobj {ERROR}
        throw''')
    start,end=block[0]['start'],block[-1]['end']
    write(path,'CloseBytes',dict(
        guard=head.code(start,end),status=head.slot(STATUS),options=head.slot(OPTIONS),
        field=head.token(site-2,field),message=head.token(site,'Interim close'),error=head.token(site+1,ERROR),
        **{k:list(head.data[k].to_bytes(4,'little')) for k in ('closing','nomination')}))
    print('Head interim test',start,field,'throw',end-1)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
