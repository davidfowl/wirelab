"""Emit the method decision matrix and the three nonempty Allow values."""
from pathlib import Path
import json, os, subprocess

def generate():
    env=dict(os.environ,LEAN_PATH=str(Path('lean').resolve()))
    subprocess.run(['lean','-o','Methods.olean','Methods.lean'],cwd='lean',env=env,check=True)
    cells=json.loads(subprocess.check_output(['lean','EmitMethods.lean'],cwd='lean',env=env,text=True))
    if len(cells)!=20 or set(cells)!={0,204,404,405,501}: raise ValueError('bad method matrix')
    banner='// Generated from lean/Methods.lean. GET, HEAD, POST, OPTIONS, unsupported.\n'
    rows=''.join('        '+', '.join(map(str,cells[i:i+5]))+',\n' for i in range(0,20,5))
    verbs=['GET','HEAD','POST','OPTIONS']
    values=[', '.join(v for j,v in enumerate(verbs) if cells[i*5+j]<400) for i in range(4)]
    strings=', '.join(json.dumps(v) for v in values)
    Path('direct/csharp/MethodTable.g.cs').write_text(banner+'''static class MethodTable {
    private static readonly int[] Cells = {
'''+rows+'''    };
    private static readonly string[] Methods = { '''+strings+''' };
    public static int Step(int resource, int verb) => Cells[resource * 5 + verb];
    public static string Allow(int resource) => Methods[resource];
}
''')
    Path('direct/blood/method_table.blood').write_text(banner+'''namespace wire

priv fn method_step(resource: u64, verb: u64) -> u16 {
    let cells: [u16; 20] = [
'''+rows.rstrip().rstrip(',')+'''
    ]
    cells[resource*5 + verb]
}

priv fn allow_value(resource: u64) -> str {
    match resource {
'''+''.join(f'        {i} => "{values[i]}",\n' for i in range(1,4))+'''        _ => "",
    }
}
''')
    Path('rattle/src/method_table.rs').write_text(banner+'''pub fn step(resource: usize, verb: usize) -> usize {
    const CELLS: [usize; 20] = [
'''+rows+'''    ];
    CELLS[resource * 5 + verb]
}

pub fn allow(resource: usize) -> &'static str {
    ['''+strings+'''][resource]
}
''')

if __name__=='__main__': generate()
