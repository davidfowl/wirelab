"""Normal path through Upload.MoveNext and the complete Gate.Step body."""
from pathlib import Path
import sys,re
if __package__: from .dispatch_path import Machine
else: from dispatch_path import Machine

def extract(assembly,path):
    u,g=(Machine(assembly,n) for n in ('Upload','step'))
    step='Gate::Int32 Step(Boolean, Int32, Int32)'
    lookup='Gate::Int32 Lookup(Int32, Int32)'
    send='Wire::System.Threading.Tasks.Task SendBody(System.IO.Stream, Byte[], Int32, Boolean)'
    pc=u.find(step)
    initial,advance=[p for p,r in u.rows.items() if r['name'] in ('stfld','ldflda')
        and re.fullmatch(r'Wire\+<Upload>d__\d+::Int32 <i>5__\d+',r['symbol'] or '')]
    test=advance+5
    if (u.rows[initial+5]['targets']!=[test] or u.rows[test+8]['targets']!=[initial+10]
        or u.rows[pc+7]['targets']!=[pc+52] or u.rows[pc+35]['name']!='call'):
        raise ValueError("Unexpected loop or send target")
    def field(desc): return u.field(desc+r'5__\d+')
    result='System.ValueTuple`4[System.Int32,Mode,System.Int32,System.Boolean]'
    values=dict(body=list(g.raw),bound=[g.raw[2]],lookup=g.operand(g.find(lookup),lookup),
        start=u.fragment(initial-2,initial+5),advance=u.fragment(advance-11,test),
        test=u.fragment(test,test+8),branch=list(u.raw[test+8:test+9]),
        release=u.fragment(pc-37,pc+52),step=u.operand(pc,step),send=u.operand(pc+35,send),
        counter=field('Int32 <i>'),sent=field('Boolean <sent>'),
        status=u.operand(pc-36,result+'::Int32 Item1'),
        mode=u.operand(pc-28,result+'::Mode Item2'),size=u.operand(pc-21,result+'::Int32 Item3'),
        writer=field('System.Threading.Tasks.Task <writer>'),source=u.field('System.IO.Stream source'),
        buf=field(r'Byte\[\] <buf>'),first=field('Int32 <first>'),trace=u.field('Boolean trace'))
    with path.open('w') as f:
        print('namespace BudgetBytes',file=f)
        for k,v in values.items():
            if k=='bound': print(f'def bound : Nat := {v[0]}',file=f)
            else: print(f'def {k} : List Nat := {v}',file=f)
        print('end BudgetBytes',file=f)

if __name__=='__main__': extract(sys.argv[1],Path(sys.argv[2]))
