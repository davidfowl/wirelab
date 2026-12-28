"""Match Wire.LineStorage to the two capacity cases and prefix copy in Growth.lean."""
from shutil import copy
import subprocess

from verification.body import Body, INSPECT


def inspector(tmp_path):
    """Extend a private copy of the normal .NET 11 reader, leaving CI unchanged."""
    source = INSPECT.parents[3]
    for name in ("Inspect.csproj", "BufferedLine.cs"):
        copy(source / name, tmp_path)
    program = (source / "Program.cs").read_text()
    selector = 'or "Fill", _];'
    signature = 'var body=method.GetMethodBody()'
    if program.count(selector) != 1 or program.count(signature) != 1:
        raise ValueError("review inspector")
    program = program.replace(selector, 'or "Fill" or "LineStorage", _];')
    guard = """if (reading && args[0] == "LineStorage" &&
    (method.ReturnType != typeof(byte[]) || method.IsStatic ||
     !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(int), typeof(int) })))
    throw new InvalidDataException("unexpected LineStorage signature");
"""
    (tmp_path / "Program.cs").write_text(program.replace(signature, guard + signature))
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=tmp_path, check=True)
    return tmp_path / "bin/Release/net11.0/Inspect.dll"


def check(helper: Body):
    # Under Growth.append's caller bounds, add cannot overflow. Match the
    # signed capacity comparison, then both branches of Growth.rent. The
    # pool may round up. Only the prefix [0,count) survives replacement.
    pool = "System.Buffers.ArrayPool`1[System.Byte]"
    span = "System.Span`1[System.Byte]"
    rows = helper.match(0, f"""ldarg.1 System.Int32 count
        ldarg.2 System.Int32 append
        add
        stloc.0 System.Int32 needed
        ldarg.0 this
        ldfld Wire::Byte[] splitLine
        stloc.1 System.Byte[] current
        ldloc.1 System.Byte[] current
        brfalse.s
        ldloc.1 System.Byte[] current
        ldlen
        conv.i4
        ldloc.0 System.Int32 needed
        blt.s
        ldloc.1 System.Byte[] current
        ret
        call {pool}::{pool} get_Shared()
        ldloc.0 System.Int32 needed
        ldc 256
        ble.s
        ldc 8192
        br.s
        ldc 256
        callvirt {pool}::Byte[] Rent(Int32)
        stloc.2 System.Byte[] next
        ldarg.0 this
        ldfld Wire::Byte[] splitLine
        stloc.3 System.Byte[] prior
        ldloc.3 System.Byte[] prior
        brfalse.s
        ldloc.3 System.Byte[] prior
        ldc 0
        ldarg.1 System.Int32 count
        call System.MemoryExtensions::{span} AsSpan[Byte](Byte[], Int32, Int32)
        stloc.s {span} #4
        ldloca.s {span} #4
        ldloc.2 System.Byte[] next
        call {span}::{span} op_Implicit(Byte[])
        call {span}::Void CopyTo({span})
        call {pool}::{pool} get_Shared()
        ldloc.3 System.Byte[] prior
        ldc 1
        callvirt {pool}::Void Return(Byte[], Boolean)
        ldarg.0 this
        ldloc.2 System.Byte[] next
        dup
        stloc.s System.Byte[] #5
        stfld Wire::Byte[] splitLine
        ldloc.s System.Byte[] #5
        ret""")
    if (len(helper.rows) != len(rows) or helper.roots != {0} or len(helper.data["locals"]) != 6
            or any(helper.data[k] for k in ("catches", "filters", "finalizers"))):
        raise ValueError("unexpected LineStorage shape")
    if helper.slot(f"{span} #4") != 4 or helper.slot("System.Byte[] #5") != 5:
        raise ValueError("unexpected LineStorage scratch slots")
    targets = {8: 16, 13: 16, 19: 22, 21: 23, 29: 43}
    for i, row in enumerate(rows):
        expected = [rows[targets[i]]["start"]] if i in targets else []
        if row["targets"] != expected:
            raise ValueError(f"LineStorage branch at instruction {i}")
