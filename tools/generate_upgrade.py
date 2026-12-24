"""A list of offers needs membership. A single-layer switch needs exact selection."""
import json,os,subprocess
from pathlib import Path

def generate():
    env=dict(os.environ,LEAN_PATH=str(Path('lean').resolve()))
    subprocess.run(['lean','-o','Upgrade.olean','Upgrade.lean'],cwd='lean',env=env,check=True)
    cells=json.loads(subprocess.check_output(['lean','EmitUpgrade.lean'],cwd='lean',env=env,text=True))
    if len(cells)!=8 or any(x not in range(4) for x in cells): raise ValueError('unexpected transition')
    banner='// Generated from lean/Upgrade.lean. Columns are other, exact match. Skip empty members.\n'
    data=', '.join(map(str,cells))
    Path('src/csharp/UpgradeTable.g.cs').write_text(banner+'''static class UpgradeTable {
    private static readonly int[] Cells = { '''+data+''' };
    public static int Step(int state, int match) => Cells[state * 2 + match];
}
''')
    Path('src/blood/upgrade_table.blood').write_text(banner+'''namespace wire

priv fn upgrade_step(state: u64, hit: bool) -> u64 {
    let cells: [u64; 8] = ['''+data+''']
    cells[state*2 + (if hit { 1 } else { 0 })]
}
''')
    Path('src/rattle/src/upgrade_table.rs').write_text(banner+'''pub fn step(state: usize, hit: bool) -> usize {
    const CELLS: [usize; 8] = ['''+data+'''];
    CELLS[state*2 + hit as usize]
}

// Compatibility builds only. Native builds use upgrade/src/lib.rt.
pub fn charge(used: usize) -> usize {
    if used < 16 { used + 1 } else { 0 }
}
''')

if __name__=='__main__': generate()
