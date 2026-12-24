"""Lower the Lean entity-tag octet classification to the three direct readers."""
import json, os, subprocess
from pathlib import Path

def generate():
    env=dict(os.environ,LEAN_PATH=str(Path('lean').resolve()))
    subprocess.run(['lean','-o','TagSyntax.olean','TagSyntax.lean'],cwd='lean',env=env,check=True)
    cells=json.loads(subprocess.check_output(['lean','EmitTagSyntax.lean'],cwd='lean',env=env,text=True))
    if len(cells)!=256 or set(cells)!={0,1,2}: raise ValueError('bad tag alphabet')
    banner='// Generated from lean/TagSyntax.lean. Invalid 0, data 1, closing quote 2.\n'
    rows=''.join('        '+', '.join(map(str,cells[i:i+32]))+',\n' for i in range(0,256,32))
    Path('direct/csharp/TagTable.g.cs').write_text(banner+'''static class TagTable {
    private static readonly int[] Cells = {
'''+rows+'''    };
    public static int Step(int octet) => Cells[octet];
}
''')
    Path('direct/blood/tag_table.blood').write_text(banner+'''namespace wire

priv fn tag_byte(b: u8) -> u8 {
    let cells = b"'''+''.join(map(str,cells))+'''"
    cells[b.to_u64()] - 48
}
''')
    Path('rattle/src/tag_table.rs').write_text(banner+'''pub fn step(b: u8) -> u8 {
    const CELLS: [u8; 256] = [
'''+rows+'''    ];
    CELLS[b as usize]
}
''')

if __name__=='__main__': generate()
