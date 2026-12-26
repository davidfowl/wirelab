"""Trace the sole empty flag from the ordinary status check to Policy.Select."""
from pathlib import Path
import sys
if __package__: from .body import Body, write
else: from body import Body, write

SELECT = 'Policy::Mode Select(Role, Transfer, Length)'
STATUS, HEAD, EMPTY = 'System.Int32 status', 'System.Boolean headOnly', 'System.Boolean empty'
CODING, LENGTH = 'Transfer coding', 'System.String length'

def extract(assembly,path):
    head=Body(assembly,'ordinary')
    [store]=head.writes(EMPTY)
    if store-15!=head.only('Unexpected switch')+3: raise ValueError('Unexpected status guard')
    choose=head.match(store-15,f'''
        ldarg {HEAD}
        brtrue.s
        ldloc {STATUS}
        ldc 200
        blt.s
        ldloc {STATUS}
        ldc
        beq.s
        ldloc {STATUS}
        ldc
        ceq
        br.s
        ldc 1
        br.s
        ldc 1
        stloc {EMPTY}''')
    select=head.only(SELECT)
    invoke=head.match(select-11,f'''
        ldloc {EMPTY}
        brtrue.s
        ldc 1
        br.s
        ldc 2
        ldloc {CODING}
        ldloc {LENGTH}
        brfalse.s
        ldc 1
        br.s
        ldc 0
        call {SELECT}''')
    noContent,last=(head.number(store+k) for k in (-9,-6))
    if not 0<=noContent<256<=last<512: raise ValueError('Unexpected status constants')
    write(path,'ReaderBytes',dict(
        choose=head.code(choose[0]['start'],choose[-1]['end']),
        invoke=head.code(invoke[0]['start'],invoke[-1]['end']),
        headOnly=head.slot(HEAD),status=head.slot(STATUS),emptySlot=head.slot(EMPTY),
        codingSlot=head.slot(CODING),lengthSlot=head.slot(LENGTH),
        policy=head.token(select,SELECT),noContent=noContent,lastCode=last-256))
    print('Head flag',choose[0]['start'],'store',choose[-1]['start'],'status comparisons',noContent,last,
          'Select',invoke[-1]['start'])

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
