"""Export the entire release Chunk method and resolve metadata operands by signature."""
from pathlib import Path
import sys
if __package__:
    from .dispatch_path import Machine
else:
    from dispatch_path import Machine

def extract(assembly,path):
    m=Machine(assembly,'chunk')
    symbols={
        'length':'System.String::Int32 get_Length()',
        'charAt':'System.String::Char get_Chars(Int32)',
        'hexDigit':'System.Char::Boolean IsAsciiHexDigit(Char)',
        'slice':'System.String::System.String Substring(Int32, Int32)',
        'count':'Wire::Int32 Count(System.String, Int32)',
        'classifyByte':'ExtClassTable::Int32 Step(Int32)',
        'advance':'ExtensionTable::Int32 Step(Int32, Int32)',
        'invalid':'System.IO.InvalidDataException::Void .ctor()'}
    with Path(path).open('w') as out:
        print('namespace ChunkBytes',file=out)
        print('def code : List Nat :=',list(m.raw),file=out)
        for key,symbol in symbols.items():
            [token]={tuple(m.operand(pc,symbol)) for pc,r in m.rows.items() if r['symbol']==symbol}
            print('def',key,': List Nat :=',list(token),file=out)
        print('end ChunkBytes',file=out)
if __name__=='__main__': extract(*sys.argv[1:])
