"""Extract the three condition checks into a private export of the public app."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PIN = "e204023f0d454caf4c837131e8221ba40da8bed7"
APP = "examples/apps/csharp"


def loop(source, name):
    start = source.index("        HttpField? condition = null;")
    end = source.index("\n\n", start)
    body = source[start:end].replace("HttpField? condition =", "condition =")
    body = body.replace("request.Headers", "fields").replace("return new(400);", "return false;")
    return f"""    [MethodImpl(MethodImplOptions.NoInlining)]
    static bool {name}(IReadOnlyList<HttpField> fields, out HttpField? condition)
    {{
{body}
        return true;
    }}

"""


def build(root):
    root.mkdir(parents=True, exist_ok=True)
    tree = root / "tree"
    tree.mkdir()
    data = subprocess.check_output(["git", "archive", PIN, "Directory.Build.props", "global.json",
                                    "src/csharp", APP])
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    board = tree / APP / "TaskBoard.cs"
    stock = board.read_text()
    code = loop(stock, "Stock")
    subprocess.run(["git", "apply", HERE.parent.parent / "first/build/indexed.patch"], cwd=tree, check=True)
    code += loop(board.read_text(), "Indexed")
    board.write_text(stock)
    subprocess.run(["git", "apply", HERE.parent / "build/array.patch"], cwd=tree, check=True)
    array = board.read_text()
    supported = "    static bool Supported("
    if stock[stock.index(supported):] != array[array.index(supported):]:
        raise ValueError("changed tag validation")
    code += "    [MethodImpl(MethodImplOptions.NoInlining)]\n" + array[array.index("    static bool TryCondition("):]
    board.write_text("using Http11;\nusing System.Runtime.CompilerServices;\nstatic partial class Scans\n{\n" + code)
    (tree / APP / "Program.cs").write_bytes((HERE / "Program.cs").read_bytes())
    subprocess.run(["dotnet", "publish", tree / APP, "-c", "Release", "--disable-build-servers",
                    "-r", "linux-x64", "--self-contained", "-p:PublishAot=true", "-p:InvariantGlobalization=true",
                    "-p:CppCompilerAndLinker=g++", "-p:ServerGarbageCollection=true", f"-p:PathMap={tree}=/src",
                    "-o", root / "app"], check=True)
    for path in (board, root / "app/Apps"):
        print(path.name, sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
