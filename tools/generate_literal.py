"""Emit the IPvFuture recognizer from the proved Lean transition function."""
from pathlib import Path
import json,os,subprocess

def generate():
    env=dict(os.environ,LEAN_PATH=str(Path('lean').resolve()))
    subprocess.run(['lean','-o','Literal.olean','Literal.lean'],cwd='lean',env=env,check=True)
    subprocess.run(['lean','-o','EmitLiteral.olean','EmitLiteral.lean'],cwd='lean',env=env,check=True)
    values=json.loads(subprocess.check_output(['lean','PrintLiteral.lean'],cwd='lean',env=env,text=True))
    if len(values)!=768 or set(values)!=set(range(1,6)): raise ValueError('invalid literal DFA')
    banner='// Generated from lean/Literal.lean. Six states by 128 ASCII bytes. Accept 4, reject 5.\n'
    rows=',\n'.join('        '+','.join(map(str,values[i:i+32])) for i in range(0,768,32))
    Path('direct/csharp/LiteralTable.g.cs').write_text(banner+'''static class LiteralTable {
    private static readonly int[] Cells = {
'''+rows+'''
    };
    public static int Step(int state, int c) => Cells[state * 128 + c];
}
''')
    Path('direct/blood/literal_table.blood').write_text(banner+'''namespace wire

priv fn ipv_future(d: [u8]) -> bool {
    let cells: [u8; 768] = [
'''+rows+'''
    ]
    let state: u64 = 0
    for c in d {
        if c >= 128 { return false }
        state = cells[state*128 + c.to_u64()].to_u64()
        if state == 5 { return false }
    }
    state == 4
}
''')
    Path('rattle/src/literal_table.rs').write_text(banner+'''pub fn accepts(bytes: &[u8]) -> bool {
    const CELLS: [u8; 768] = [
'''+rows+'''
    ];
    let mut state = 0;
    for &c in bytes {
        if c >= 128 { return false; }
        state = CELLS[state * 128 + c as usize] as usize;
        if state == 5 { return false; }
    }
    state == 4
}
''')

if __name__=='__main__': generate()
