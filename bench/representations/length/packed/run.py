"""Run the same checked loops on shipping C# and safe short-field alternatives."""
import argparse
import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..decimal.run import save_samples
from ...segments.build import build

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SOURCE = ROOT / "src/csharp/Server.cs"
METHODS = ("ShippingByte", "ShippingChar", "PairsByte", "PairsChar", "PackedByte", "FrameworkByte")


def source():
    text = SOURCE.read_text()
    return text[text.index("    static int Count<T>"):text.index("    // RFC 9112 §§7.1–7.1.1.")]


def candidate(name):
    if name == "Pairs":
        raw = source()
        start = raw.index("        int n = 0;")
        end = raw.index("        if (n > Limit)")
        return (HERE / "Pairs.cs.inc").read_text() + raw[:start] + "        int n = Pairs(s);\n" + raw[end:]
    if name == "Packed":
        code = (HERE / "Packed.cs.inc").read_text()
        body = "int n = Packed(s);"
    elif name == "Framework":
        code = ""
        body = """if (!char.IsAsciiDigit((char)s[0]) ||
            !Utf8Parser.TryParse(s, out long parsed, out int used) || parsed < 0 || used != s.Length)
            throw new InvalidDataException();
        int n = (int)parsed;"""
    else:
        raise ValueError(name)
    return code + """    static int Count(ReadOnlySpan<byte> s)
    {
        if ((uint)(s.Length - 1) >= 8) return LongOrEmptyLength(s);
        """ + body + """
        if (n > Limit) throw new Rejection(413);
        return n;
    }

""" + source()


def generate():
    yield """using System.Buffers.Binary;
using System.Buffers.Text;
using System.Runtime.CompilerServices;
static partial class Trial
{"""
    for name in ("Shipping", "Pairs", "Packed", "Framework"):
        code = source() if name == "Shipping" else candidate(name)
        yield code.replace("Count", "Read" + name).replace("LongOrEmptyLength", name + "Long")
    yield (HERE / "Check.cs.inc").read_text()
    yield "    static readonly (string, Func<Input[], int, long>)[] Readers = ["
    for mode in METHODS:
        yield f'        ("{mode}", Loop{mode}),'
    yield "    ];"
    for mode in METHODS:
        kind = "char" if mode.endswith("Char") else "byte"
        arg = "x.Text" if kind == "char" else "x.Bytes"
        name = mode[:-4]
        yield f"""    static long Loop{mode}(Input[] inputs, int count)
    {{
        long sum = 0;
        for (int i = 0; i < count; i++)
        {{
            var x = inputs[i & (inputs.Length - 1)];
            sum += Read{name}((ReadOnlySpan<{kind}>){arg});
        }}
        return sum;
    }}"""
    yield "}"


def component(out):
    path = HERE.parent / "decimal/Trial.cs"
    text = path.read_text()
    text = text[:text.index("    // Move the size")] + text[text.index("    sealed class Input"):]
    text = text.replace('if (args is ["check"]) return;', 'if (args is ["check"]) { CheckDigits(); return; }')
    text = text.replace('"0003", new string', '"0003", "12", "123456", "7654321", new string')
    text = text.replace('values[..7]', 'values[..^1]').replace('values[7]', 'values[^1]')
    text = text.replace('values[..5]', 'values[..^1]')
    env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="1")
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        (work / "Trial.cs").write_text(text)
        (work / "Generated.cs").write_text("\n".join(generate()))
        (work / "Trial.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <OutputType>Exe</OutputType>
    <ImplicitUsings>enable</ImplicitUsings>
    <AllowUnsafeBlocks>false</AllowUnsafeBlocks>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
</Project>""")
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"], cwd=work, check=True)
        command = ["dotnet", "bin/Release/net11.0/Trial.dll"]
        jit = out / "jit.txt"
        if jit.exists():
            raise FileExistsError(jit)
        subprocess.run(command + ["check"], cwd=work, check=True,
                       env=dict(env, DOTNET_JitDisasm="Trial:*", DOTNET_JitStdOutFile=str(jit)))
        with (out / "sizes.csv").open("w", newline="") as target:
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(["method", "fullopts_bytes"])
            for method, size in re.findall(r"^; Assembly listing for method Trial:(\w+(?:\[\w+\])?)\(.* \(FullOpts\)$"
                                           r"[\s\S]*?^; Total bytes of code (\d+)$", jit.read_text(), re.M):
                if method.startswith(("Read", "Pairs", "Loop", "Packed", "Shipping", "Framework")):
                    writer.writerow([method, size])
        for direction in ("forward", "reverse"):
            raw = subprocess.check_output(command + [direction], cwd=work, env=env, text=True)
            save_samples(raw.splitlines(), out / (direction + ".csv"))


def servers(out, name):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        for tree in ("src/csharp", "examples/csharp"):
            shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj"))
        code = SOURCE.read_text().replace(source(), candidate(name))
        (work / "src/csharp/Server.cs").write_text("using System.Buffers.Binary;\n" + code)
        for meter in (False, True):
            folder = out / "meter" if meter else out
            build(ROOT, folder / "before", meter)
            build(work, folder / "after", meter)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--server", choices=("Pairs", "Packed", "Framework"))
    args = parser.parse_args()
    if args.server:
        servers(args.out.resolve(), args.server)
    else:
        component(args.out.resolve())
