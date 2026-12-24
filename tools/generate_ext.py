"""Generate the chunk extension recognizer, common to all direct readers."""
from pathlib import Path
import ast,os,subprocess

def generate(build=True):
    env=dict(os.environ,LEAN_PATH=str(Path("lean").resolve()))
    if build:
        subprocess.run(["lean","-o","ChunkExt.olean","ChunkExt.lean"],cwd="lean",env=env,check=True)
    classes,cells=ast.literal_eval(subprocess.check_output(["lean","EmitChunkExt.lean"],cwd="lean",env=env,text=True))
    if len(classes)!=256 or len(cells)!=100 or max(classes)>7 or max(cells)>9:
        raise ValueError("unexpected scanner layout")
    note="// Generated from lean/ChunkExt.lean. State 0 starts, 9 rejects. Column 8 ends the line.\n"
    def rows(values,n):
        return "".join("        "+", ".join(map(str,values[i:i+n]))+",\n" for i in range(0,len(values),n))
    Path("direct/csharp/ExtensionTable.g.cs").write_text(note+"""static class ExtClassTable {
    static readonly int[] Cells = {
"""+rows(classes,16)+"""    };
    public static int Step(int b) => Cells[b];
}
static class ExtensionTable {
    static readonly int[] Cells = {
"""+rows(cells,10)+"""    };
    public static int Step(int state, int kind) => Cells[state*10+kind];
}
""")
    Path("rattle/src/extension_table.rs").write_text(note+"""pub fn valid(bytes: &[u8]) -> bool {
    const CLASS: [u8; 256] = [
"""+rows(classes,16)+"""    ];
    const NEXT: [u8; 100] = [
"""+rows(cells,10)+"""    ];
    let mut q = 0usize;
    for &b in bytes {
        q = NEXT[q*10 + CLASS[b as usize] as usize] as usize;
        if q == 9 { return false; }
    }
    NEXT[q*10 + 8] == 0
}
""")
    Path("direct/blood/extension_table.blood").write_text(note+'''namespace wire

priv fn extensions_valid(d: [u8]) -> bool {
    let classes = b"'''+''.join(map(str,classes))+'''"
    let cells = b"'''+''.join(map(str,cells))+'''"
    let q: u64 = 0
    for b in d {
        let kind = classes[b.to_u64()] - 48
        q = (cells[q*10 + kind.to_u64()] - 48).to_u64()
        if q == 9 { return false }
    }
    cells[q*10 + 8] == 48
}
''')

if __name__=="__main__": generate()
