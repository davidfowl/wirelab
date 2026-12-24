"""HTTP/1.1 receive policy on the two single-digit version components."""
from pathlib import Path
import json, os, subprocess

def generate():
    env=dict(os.environ,LEAN_PATH=str(Path('lean').resolve()))
    subprocess.run(['lean','-o','StartLine.olean','StartLine.lean'],cwd='lean',env=env,check=True)
    cells=json.loads(subprocess.check_output(['lean','EmitVersion.lean'],cwd='lean',env=env,text=True))
    if len(cells)!=100 or set(cells)!={0,400,505}: raise ValueError('bad version matrix')
    banner='// Generated from lean/StartLine.lean. Rows are major versions and columns are minor versions.\n'
    rows=''.join('        '+', '.join(map(str,cells[i:i+10]))+',\n' for i in range(0,100,10))
    Path('direct/csharp/VersionTable.g.cs').write_text(banner+'''static class VersionTable {
    private static readonly int[] Cells = {
'''+rows+'''    };
    public static int Step(int major, int minor) => Cells[major * 10 + minor];
}
''')
    Path('direct/blood/version_table.blood').write_text(banner+'''namespace wire

pub fn version_step(major: u8, minor: u8) -> u16 {
    if major >= 10 || minor >= 10 { return 400 }
    let cells: [u16; 100] = [
'''+rows.rstrip().rstrip(',')+'''
    ]
    cells[major.to_u64()*10 + minor.to_u64()]
}
''')
    Path('rattle/src/version_table.rs').write_text(banner+'''pub fn step(major: u8, minor: u8) -> usize {
    const CELLS: [usize; 100] = [
'''+rows+'''    ];
    CELLS[major as usize * 10 + minor as usize]
}
''')

if __name__=='__main__': generate()
