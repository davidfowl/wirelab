"""Compile the finite Lean policy into read-only tables. Run from http11."""
from pathlib import Path
import subprocess

modes = subprocess.check_output(["lean","--run","lean/Policy.lean"], text=True).splitlines()
names = ["Empty","Fixed","Chunks","Eof","Switch","Reject"]
if len(modes) != 48 or not set(modes) == set(names):
    raise ValueError("unexpected Lean output")
banner = "// Generated from lean/Policy.lean via generate.py.\n"
def rows(prefix):
    return "\n".join("    "+", ".join(prefix+x for x in modes[i:i+3])+"," for i in range(0,48,3))
Path("src/csharp/Policy.g.cs").write_text(banner+"""enum Role { Request, Response, NoBody, Handoff }
enum Transfer { Absent, Chunked, Other, Invalid }
enum Length { Absent, Valid, Invalid }
enum Mode { Empty, Fixed, Chunks, Eof, Switch, Reject }
static class Policy {
    private static readonly Mode[] Table = {
"""+rows("Mode.")+"""
    };
    public static Mode Select(Role role, Transfer te, Length cl) =>
        Table[(int)role * 12 + (int)te * 3 + (int)cl];
}
""")
Path("src/rattle/src/policy.rs").write_text(banner+"""
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode { Empty, Fixed, Chunks, Eof, Switch, Reject }
#[derive(Clone, Copy)]
pub enum Role { Request, Response, NoBody, Handoff }
#[derive(Clone, Copy)]
pub enum Transfer { Absent, Chunked, Other, Invalid }
#[derive(Clone, Copy)]
pub enum Length { Absent, Valid, Invalid }

#[cfg(feature = "contracts")]
pub fn select(r: Role, t: Transfer, l: Length) -> Mode {
    match framing::select(r as u8, t as u8, l as u8) {
        0 => Mode::Empty,
        1 => Mode::Fixed,
        2 => Mode::Chunks,
        3 => Mode::Eof,
        4 => Mode::Switch,
        _ => Mode::Reject,
    }
}

#[cfg(not(feature = "contracts"))]
pub fn select(r: Role, t: Transfer, l: Length) -> Mode {
    let table = [
"""+rows("Mode::")+"""
    ];
    table[(r as usize)*12 + (t as usize)*3 + l as usize]
}
""")
Path("comparison/blood-http/policy.blood").write_text(banner+"""namespace wire

@derive(Copy, std.Eq)
pub enum Mode { Empty, Fixed, Chunks, Eof, Switch, Reject }

pub fn select(role: u64, transfer: u64, length: u64) -> Mode {
    if role >= 4 || transfer >= 4 || length >= 3 { return .Reject }
    let table: [Mode; 48] = [
"""+rows(".")+"""
    ]
    table[role * 12 + transfer * 3 + length]
}
""")

import os, json
env = dict(os.environ, LEAN_PATH=str(Path("lean").resolve()))
for mod in ["Policy","Codings"]:
    subprocess.run(["lean","-o",mod+".olean",mod+".lean"],cwd="lean",env=env,check=True)
cells = json.loads(subprocess.check_output(["lean","EmitCodings.lean"],cwd="lean",env=env,text=True))
if len(cells)!=10 or any(type(n)!=int or n not in range(5) for n in cells):
    raise ValueError("coding transition output")
codings = cells
values = ", ".join(map(str,cells))
banner = "// Generated from lean/Codings.lean via generate.py. Columns are other, chunked.\n"
for folder in ("src/csharp","comparison/kestrel"):
    Path(folder,"CodingTable.g.cs").write_text(banner+"""static class CodingTable {
    private static readonly int[] Cells = { """+values+""" };
    public static int Step(int state, int column) => Cells[state * 2 + column];
}
""")
Path("src/rattle/src/coding_table.rs").write_text(banner+"""pub fn step(state: usize, chunked: bool) -> usize {
    let cells = ["""+values+"""];
    cells[state * 2 + chunked as usize]
}
""")
for folder in ("src/blood","comparison/blood-http"):
    Path(folder,"coding_table.blood").write_text(banner+"""namespace wire

pub fn coding_step(state: u64, column: u64) -> u64 {
    if state >= 5 || column >= 2 { return 4 }
    let cells: [u64; 10] = ["""+values+"""]
    cells[state * 2 + column]
}
""")

Path("comparison/kestrel/Policy.g.cs").write_bytes(Path("src/csharp/Policy.g.cs").read_bytes())
import generate_expect
generate_expect.generate()
Path("src/blood/policy.blood").write_bytes(Path("comparison/blood-http/policy.blood").read_bytes())

subprocess.run(["lean","-o","ReplyGuard.olean","ReplyGuard.lean"],cwd="lean",env=env,check=True)
guard = json.loads(subprocess.check_output(["lean","EmitGuard.lean"],cwd="lean",env=env,text=True))
if guard != [1,1,0,1,0,0]:
    raise ValueError("review changed response validation")
values = ", ".join(map(str,guard))
banner = "// Generated from lean/ReplyGuard.lean. Columns count framing field kinds.\n"
Path("src/csharp/ReplyGuard.g.cs").write_text(banner+"""static class ReplyGuard {
    static readonly int[] Table = { """+values+""" };
    public static int Lookup(int row, int column) => Table[row * 3 + column];
    public static bool Allows(int status, bool sized, bool coded) =>
        Lookup(status < 200 || status == 204 ? 1 : 0, (sized ? 1 : 0) + (coded ? 1 : 0)) == 1;
}
""")
Path("src/blood/guard.blood").write_text(banner+"""namespace wire

priv fn allowed_reply(status: u64, sized: bool, coded: bool) -> bool {
    let row: u64 = if status < 200 || status == 204 { 1 } else { 0 }
    let col: u64 = (if sized { 1u64 } else { 0u64 }) + (if coded { 1u64 } else { 0u64 })
    let table: [u8; 6] = ["""+values+"""]
    table[row*3+col] == 1
}
""")
Path("src/rattle/src/guard.rs").write_text(banner+"""pub fn allows(status: usize, sized: bool, coded: bool) -> bool {
    let row = if status < 200 || status == 204 { 1 } else { 0 };
    let col = (sized as usize) + (coded as usize);
    ["""+values+"""][row * 3 + col] == 1
}
""")


subprocess.run(["lean","-o","Capability.olean","Capability.lean"],cwd="lean",env=env,check=True)
cap = json.loads(subprocess.check_output(["lean","EmitCapability.lean"],cwd="lean",env=env,text=True))
if len(cap)!=12 or any(x not in (0,400,501) for x in cap):
    raise ValueError("unexpected request capability policy")
values = ", ".join(map(str,cap))
banner = "// Generated from lean/Capability.lean. Columns are supported and unsupported.\n"
Path("src/csharp/Capability.g.cs").write_text(banner+"""static class Capability {
    static readonly int[] Table = { """+values+""" };
    public static int Lookup(int mode, int unsupported) => Table[mode * 2 + unsupported];
}
""")
Path("src/blood/capability.blood").write_text(banner+"""namespace wire

priv fn request_error(mode: Mode, unsupported: bool) -> u16 {
    let row: u64 = match mode {
        .Empty => 0, .Fixed => 1, .Chunks => 2, .Eof => 3, .Switch => 4, .Reject => 5,
    }
    let table: [u16; 12] = ["""+values+"""]
    table[row*2 + (if unsupported { 1u64 } else { 0u64 })]
}
""")
Path("src/rattle/src/capability.rs").write_text(banner+"""use crate::policy::Mode;
pub fn request_error(mode: Mode, unsupported: bool) -> usize {
    ["""+values+"""][mode as usize * 2 + unsupported as usize]
}
""")

subprocess.run(["lean","-o","Invitation.olean","Invitation.lean"],cwd="lean",env=env,check=True)
cells=json.loads(subprocess.check_output(["lean","EmitInvitation.lean"],cwd="lean",env=env,text=True))
if cells != [2,1,2,1,2,2]:
    raise ValueError("review changed invitation semantics")
values=", ".join(map(str,cells))
banner="// Generated from lean/Invitation.lean via generate.py. Columns are other, bare 100-continue.\n"
Path("src/csharp/InvitationTable.g.cs").write_text(banner+"""static class InvitationTable {
    private static readonly int[] Cells = { """+values+""" };
    public static int Step(int state, int column) => Cells[state * 2 + column];
}
""")
Path("src/blood/invitation_table.blood").write_text(banner+"""namespace wire

pub fn invitation_step(state: u64, bare: bool) -> u64 {
    if state >= 3 { return 2 }
    let cells: [u64; 6] = ["""+values+"""]
    cells[state * 2 + (if bare { 1 } else { 0 })]
}
""")
Path("src/rattle/src/invitation_table.rs").write_text(banner+"""pub fn step(state: usize, bare: bool) -> usize {
    let cells = ["""+values+"""];
    cells[state * 2 + bare as usize]
}
""")

import generate_line
generate_line.generate()
import generate_ext
generate_ext.generate()

import generate_version
generate_version.generate()

import generate_methods
generate_methods.generate()

import generate_conditions
generate_conditions.generate()

import generate_tag_syntax
generate_tag_syntax.generate()

import generate_literal
generate_literal.generate()

import generate_upgrade
generate_upgrade.generate()

# The line and version generators above have already compiled the Lean modules.
def c_table(name, data, width):
    rows = ["    " + ", ".join(map(str, data[i:i+width])) + ","
            for i in range(0, len(data), width)]
    return (f"static const unsigned short wl_{name}[{len(data)}] = {{" +
            "\n" + "\n".join(rows) + "\n};\n")


def emitted(module, count, allowed, prefix="Emit"):
    data = json.loads(subprocess.check_output(
        ["lean", f"{prefix}{module}.lean"], cwd="lean", env=env, text=True))
    if len(data) != count or any(type(v) != int or v not in allowed for v in data):
        raise ValueError(f"unexpected {module} table")
    return data


for module in ("Cycle", "Handoff", "Relay", "ServerHandoff"):
    subprocess.run(["lean", "-o", module + ".olean", module + ".lean"],
                   cwd="lean", env=env, check=True)
decisions = json.loads(subprocess.check_output(
    ["lean", "../src/c/Decisions.lean"], cwd="lean", env=env, text=True))
if ([len(row) for row in decisions] != [32, 256, 16] or
        any(type(v) != int or v not in (0, 1) for row in decisions for v in row)):
    raise ValueError("unexpected C exchange decisions")

Path("src/c/core/policy.h").write_text(
    "// Generated by tools/generate.py from Lean. Do not edit.\n"
    "#ifndef WL_POLICY_H\n#define WL_POLICY_H\n"
    "enum wl_mode { " + ", ".join("WL_" + n.upper() for n in names) + " };\n" +
    c_table("mode_table", ["WL_" + m.upper() for m in modes], 3) +
    c_table("coding_table", codings, 2) +
    c_table("guard_table", guard, 3) +
    c_table("capability_table", cap, 2) +
    c_table("invitation_table", cells, 2) +
    c_table("line_table", emitted("Line", 512, range(4)), 32) +
    c_table("reuse_table", decisions[0], 16) +
    c_table("eligible_table", decisions[1], 16) +
    c_table("publish_table", decisions[2], 16) +
    c_table("upgrade_table", emitted("Upgrade", 8, range(4)), 8) +
    c_table("literal_table", emitted("Literal", 768, range(1, 6), "Print"), 32) +
    c_table("version_table", emitted("Version", 100, {0, 400, 505}), 10) +
    "#endif\n")
