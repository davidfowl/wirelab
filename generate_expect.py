from pathlib import Path
import subprocess, os

def generate():
    env = dict(os.environ, LEAN_PATH=str(Path("lean").resolve()))
    subprocess.run(["lean","-o","Expect.olean","Expect.lean"],cwd="lean",env=env,check=True)
    lines=subprocess.check_output(["lean","--run","EmitExpect.lean"],cwd="lean",env=env,text=True).splitlines()
    print(*lines[:-7],sep="\n")
    limit=int(lines[-7])
    if limit!=16: raise ValueError("review changed interim quota")
    if any("sorry" in x for x in lines): raise ValueError("incomplete proof")
    values=list(map(int,lines[-6:]))
    if values != [1,0,2,0,0,2]: raise ValueError("review changed gate")
    table=", ".join(map(str,values))
    note="// Generated from lean/Expect.lean. Each row covers grant, hint and terminal.\n"
    Path("direct/csharp/Gate.g.cs").write_text(note+"""static class Gate {
    public const int MaximumInterim = """+str(limit)+""";
    static readonly int[] Table = { """+table+""" };
    public static int Lookup(int sent, int kind) => Table[sent * 3 + kind];
    public static int Step(bool sent, int status, int seen) =>
        seen >= MaximumInterim ? 2 :
        Lookup(sent ? 1 : 0, status == 100 ? 0 : status is >= 102 and < 200 ? 1 : 2);
}
""")
    Path("direct/blood/gate.blood").write_text(note+"""namespace wire

priv fn upload_limit() -> u64 { """+str(limit)+""" }

priv fn gate(sent: bool, status: u64, seen: u64) -> u8 {
    if seen >= upload_limit() { return 2 }
    let row: u64 = if sent { 3 } else { 0 }
    let col: u64 = if status == 100 { 0 } else if status >= 102 && status < 200 { 1 } else { 2 }
    let table: [u8; 6] = ["""+table+"""]
    table[row + col]
}
""")
    Path("rattle/src/gate.rs").write_text(note+"""pub const MAX_INTERIM: usize = """+str(limit)+""";
pub fn step(sent: bool, status: usize, seen: usize) -> u8 {
    if seen >= MAX_INTERIM { return 2; }
    let row = if sent { 3 } else { 0 };
    let col = match status { 100 => 0, 102..=199 => 1, _ => 2 };
    ["""+table+"""][row + col]
}
""")

if __name__=="__main__":
    generate()
