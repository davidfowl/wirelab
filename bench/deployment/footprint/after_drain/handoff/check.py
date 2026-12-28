"""Check both measured libraries. Remove the phase filter only in a fresh export."""
from hashlib import sha256
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ...idle.session.check import consumers, EXTRA
from ..report import require

HERE = Path(__file__).parent
SOURCE = "3623a4994743fb2afbbf3389222076139e9ce803"


def run(*cmd, **options):
    subprocess.run(cmd, timeout=120, check=True, **options)


def mutation(work):
    tree = work / "fault"
    tree.mkdir()
    paths = ("global.json", "Directory.Build.props", "src/csharp")
    run("tar", "-xf", "-", "-C", tree, input=subprocess.check_output(["git", "archive", SOURCE, *paths]))
    run("git", "apply", HERE / "direct.patch", cwd=tree)
    path = tree / "src/csharp/Server.cs"
    code = path.read_text()
    guard = "!serving && ex is SocketException or OutOfMemoryException"
    require(code.count(guard) == 1, "review the retry filter")
    path.write_text(code.replace(guard, "ex is SocketException or OutOfMemoryException"))
    run("dotnet", "build", tree / "src/csharp/Http11", "-c", "Release", "--disable-build-servers",
        "-o", tree / "out")
    return tree / "out/Http11.dll"


def control(root, work):
    project = work / "Control"
    project.mkdir()
    for name in ("Control.csproj", "Program.cs"):
        shutil.copyfile(HERE / "Control" / name, project / name)
    out = project / "out"
    run("dotnet", "build", project, "-c", "Release", "--disable-build-servers",
        f"-p:Library={root / 'stock/ordinary/Http11.dll'}", "-o", out)
    lines = ["-- Counters observed at shutdown. No timing or event order inferred."]
    for arm in ("stock", "clear", "missing filter"):
        broken = arm == "missing filter"
        dll = mutation(work) if broken else root / arm / "ordinary/Http11.dll"
        shutil.copyfile(dll, out / "Http11.dll")
        digest = sha256(dll.read_bytes()).hexdigest()
        result = subprocess.run(["dotnet", out / "Control.dll"], capture_output=True, text=True, timeout=20)
        if broken:
            require(result.returncode != 0 and "reports=0, injected=False, retries=1" in result.stderr,
                    "expected an unreported session fault and one spurious accept retry")
        else:
            result.check_returncode()
        reports, retries, completed = map(int, result.stdout.split())
        lines.extend(("", f'-- Http11.dll sha256 {digest}', f'trace "{arm}"',
                      "  from scenario 1 seed 0", "  expect " + ("violates classified" if broken else "holds"),
                      f"  reported({reports}) 0", f"  retried({retries}) 0", f"  completed({completed}) 0"))
    trace = root / "retry.trace"
    trace.write_text("\n".join(lines) + "\n")
    run("vigil/bin/vigil", "judge", "vigil/models/accept_retry.vigil", trace, "--unit", "ms")


def public_checks(root, work):
    for name, arm in (("stock", "stock"), ("scratch", "clear")):
        path = work / name
        path.mkdir()
        (path / "jit").symlink_to(root / arm / "ordinary", target_is_directory=True)
    with patch.object(consumers, "MODES", consumers.MODES + EXTRA + ("accept-retry",)):
        consumers.check(work, work)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as folder:
        root = Path(sys.argv[1]).resolve()
        control(root, Path(folder))
        public_checks(root, Path(folder))
