"""Check the native reuse contract and challenge public client failure observation."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from conformance import run
from verification.outbound import translate_clauses


def compile_module(work, name):
    return subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                          env=dict(os.environ, LEAN_PATH=str(work)), timeout=120,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def check_contract(work):
    for name in ("Outstanding", "ClientReuse", "ClientBoundary", "ClientReuseGate"):
        shutil.copy(root / "lean" / (name + ".lean"), work)
        if name == "ClientReuseGate":
            break
        result = compile_module(work, name)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
    source = (root / "src/rattle/outbound/src/lib.rt").read_text()
    positive = "    ensures { closing ≡ false → buffered ≡ 0 → result ≡ 1 }\n"
    if source.count(positive) != 1:
        raise ValueError("missing positive reuse obligation")
    for weakened in (False, True):
        contract = work / "reuse.rt"
        contract.write_text(source.replace(positive, "") if weakened else source)
        translate_clauses(contract, work / "ReuseClauses.lean",
                          "pub fn client_reuse(closing: bool, buffered: usize) -> u8",
                          r"closing ≡ (?:true|false)|buffered ≡ 0|0 < buffered|result ≡ [0-9]+",
                          "def clientReuseSpec (closing : Bool) (buffered result : Nat) : Prop :=")
        result = compile_module(work, "ReuseClauses")
        if result.returncode:
            raise RuntimeError(result.stdout)
        result = compile_module(work, "ClientReuseGate")
        if weakened:
            if result.returncode != 1 or "case false.zero" not in result.stdout or "⊢ result = 1" not in result.stdout:
                raise RuntimeError(result.stdout)
            print("Lean rejected a contract permitting permanent retirement.")
        else:
            if result.returncode:
                raise RuntimeError(result.stdout)
            for claim in ("exact", "agrees"):
                match = re.search(rf"'ClientReuseGate\.{claim}' depends on axioms: \[(.*?)\]", result.stdout)
                if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                    raise RuntimeError(result.stdout)
            print(result.stdout, end="")


def check_late_send(work):
    shutil.copy(root / "global.json", work)
    for path in ("src/csharp", "examples/client/csharp", "tests/library/csharp"):
        shutil.copytree(root / path, work / path, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/ClientConnection.cs"
    original = source.read_text()
    if original.count("reusable = false;") != 1:
        raise ValueError("expected a single retirement guard")
    source.write_text(original.replace("reusable = false;", "reusable = true;"))
    for path in ("examples/client/csharp", "tests/library/csharp"):
        subprocess.run(["dotnet", "build", path, "-c", "Release", "--disable-build-servers",
                        "-p:UseSharedCompilation=false"], cwd=work, check=True, timeout=180)
    cases = {c["id"]: c for c in json.loads(run.CASES.read_text())["cases"]}
    example = work / "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"
    checks = work / "tests/library/csharp/bin/Release/net11.0/Checks.dll"
    [old] = run.observe("client", [cases["client.short-fixed"]], ["dotnet", str(example), "{port}"], 0)
    if not old["passed"]:
        raise RuntimeError(old)
    # Feed the same bytes as client.short-fixed to the public two-call probe.
    data = cases["client.short-fixed"]["responses"][0]
    case = dict(cases["eof.fixed"], head=data[:-2], encoded="abc", decoded="abc", cut=len(data))
    [new] = run.observe("eof", [case], ["dotnet", str(checks), "--eof", "{port}"], 0)
    length = len(run.wire(case["head"] + case["encoded"]))
    expected = f"whole cut {len(data)}/{length}: unexpected request after final input expected b'', got b'G'"
    if new["passed"] or new["error"] != expected:
        raise RuntimeError(new)
    print("The short-body check passed. After EOF the altered connection sent a second GET.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check_contract(Path(temp))
        check_late_send(Path(temp))
