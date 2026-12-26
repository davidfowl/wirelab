"""Snapshot the guard immediately after Status returns in Head."""
from pathlib import Path
import sys
if __package__: from .body import Body, write
else: from body import Body, write

STATUS = 'System.Int32 status'
ERROR = 'System.IO.InvalidDataException::Void .ctor(System.String)'

def extract(assembly,path):
    head=Body(assembly,'ordinary')
    i=head.only('Wire::Int32 Status(System.String)')+1
    block=head.match(i,f'''
        stloc {STATUS}
        ldloc {STATUS}
        ldc
        bne.un.s
        ldstr Unexpected switch
        newobj {ERROR}
        throw''')
    if head.writes(STATUS)!=[i]: raise ValueError('Unexpected update of the status')
    start,end=block[0]['start'],block[-1]['end']
    values=dict(code=head.code(start,end),status=head.slot(STATUS),constant=head.number(i+2),
                message=head.token(i+4,'Unexpected switch'),error=head.token(i+5,ERROR))
    write(path,'OrdinaryBytes',values)
    print('Head status store',start,'guard constant',values['constant'],'throw',end-1)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
