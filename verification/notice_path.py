"""Export the status decision and backward edge that keeps the same reader."""
from pathlib import Path
import sys
if __package__: from .dispatch_path import Machine
else: from dispatch_path import Machine

def extract(assembly,path):
    m=Machine(assembly,'Receive')
    tupleType='System.ValueTuple`4[System.Int32,Mode,System.Int64,System.Boolean]'
    result='System.Runtime.CompilerServices.TaskAwaiter`1['+tupleType+']::'+tupleType+' GetResult()'
    head='Wire::System.Threading.Tasks.Task`1['+tupleType+'] Head(Boolean)'
    begin=m.find(head)-17
    start=m.find(result)-2
    reject=m.find('Too many interim responses')
    again=reject-31
    # A normal completion reaches the straight-line inspection block.
    # Entry to the loop goes to the test, while a notice increments first.
    if m.rows[begin-5]['targets']!=[again+18] or m.rows[start+74]['targets']!=[again] or m.rows[reject-5]['targets']!=[begin]:
        raise ValueError('Unexpected branch destinations')
    if any(again<p<reject+11 and p!=again+18 for p in m.targets):
        raise ValueError('Interior jump into loop test')
    if any(r['name'] in ('stfld','ldflda') and (r['symbol'] or '').endswith('System.String method')
           for r in m.rows.values()):
        raise ValueError('Unexpected update of captured method')
    # The compiler can renumber the temporary when the state machine changes.
    # Resolve its type here. Lean checks the exact store and reload operands.
    slot=m.raw[again+7]
    if slot>=len(m.locals) or m.locals[slot]!='System.Int32':
        raise ValueError('Expected an Int32 loop temporary')
    def octets(n): return list(n.to_bytes(4,'little',signed=True))
    values=dict(
        init=m.fragment(begin-19,begin),inspectReply=m.fragment(start,start+79),
        loop=list(m.raw[again:reject+11]),jumpTest=octets(again+18-begin),
        jumpIncrement=octets(again-(start+79)),jumpReader=octets(begin-reject),
        result=m.operand(start+2,result),reply=m.field(r'Int32 <status>5__\d+'),
        close=m.field(r'Boolean <close>5__\d+'),counter=m.field(r'Int32 <i>5__\d+'),
        message=m.operand(reject,'Too many interim responses'),
        error=m.operand(reject+5,'System.IO.InvalidDataException::Void .ctor(System.String)'),
        threshold=m.raw[start+70],quota=m.raw[again+25],incrementSlot=slot)
    for n,(offset,ty) in enumerate([(12,'Int32'),(24,'Mode'),(32,'Int64'),(41,'Boolean')],1):
        values['item'+str(n)]=m.operand(start+offset,f'{tupleType}::{ty} Item{n}')
    print('Receive status limit',values['threshold'],'notice edge',start+74,again,'guard',again+18,
          'quota',values['quota'],'back to',begin,'or throw',reject+10)
    with path.open('w') as f:
        print('namespace NoticeBytes',file=f)
        for k,v in values.items():
            ty='Nat' if isinstance(v,int) else 'List Nat'
            print(f'def {k} : {ty} := {v}',file=f)
        print('end NoticeBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
