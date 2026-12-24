"""Recognize the two read-task / writer / WhileSending / GetAwaiter sequences."""
from pathlib import Path
import sys
if __package__: from .dispatch_path import Machine
else: from dispatch_path import Machine

def extract(dll,out):
    m=Machine(dll,'Upload')
    fields={'writer':m.field('System.Threading.Tasks.Task <writer>5__\\d+')}
    for name,value,short,reader in [
        ('head','System.ValueTuple`4[System.Int32,Mode,System.Int32,System.Boolean]','ValueTuple`4','Head(Boolean)'),
        ('body','Wire+Trailer[]','Trailer[]','Pump(Mode, Int32, System.IO.MemoryStream, System.IO.Stream)')]:
        task=f'System.Threading.Tasks.Task`1[{value}]'
        start='Wire::'+task+' '+reader
        wrap=f'Wire::{task} WhileSending[{short}]({task}, System.Threading.Tasks.Task)'
        awaiter=task+f'::System.Runtime.CompilerServices.TaskAwaiter`1[{value}] GetAwaiter()'
        first,second=m.find(start),m.find(wrap)
        if not first<second<=first+11: raise ValueError('Unexpected argument length')
        fields[name+'Read']=m.operand(first,start)
        fields[name+'Wrap']=m.operand(second,wrap)
        fields[name+'Await']=m.operand(second+5,awaiter)
        fields[name+'Code']=m.fragment(first,second+10)
    with Path(out).open('w') as f:
        print('namespace WriterBytes',file=f)
        for key,value in fields.items():
            print(f'def {key} : List Nat := {value}',file=f)
        print('end WriterBytes',file=f)
if __name__=='__main__': extract(*sys.argv[1:])
