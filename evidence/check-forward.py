"""Translate the actual target-form obligations, then prove sufficiency and show a missing rule."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance.forward import cases, observe
from verification.forward import extract
from verification.outbound import translate_clauses


def contract(source, dest, name):
    translate_clauses(source, dest,
                      "pub fn target_form(proxy: bool, star: bool, options: bool) -> u8",
                      r"(?:proxy|star|options) ≡ (?:true|false)|result ≡ [0-9]+",
                      f"def {name} (proxy star options : Bool) (result : Nat) : Prop :=")
    return dest.read_text()


def check_writer(work):
    library = ROOT / "src/csharp/Http11/bin/Release/net11.0/Http11.dll"
    code = extract(library)
    (work / "AuthorityBytes.lean").write_text(f"def AuthorityBytes.code : List Nat := {code}\n")
    for module in ("Authority", "AuthorityBytes", "AuthorityIL"):
        if module != "AuthorityBytes":
            shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        subprocess.run(["lean", "-o", module + ".olean", module + ".lean"],
                       env=dict(os.environ, LEAN_PATH=str(work)), cwd=work, check=True)
    print("Checked the client authority selector and immediate CIL arguments.")

    # A correct helper is insufficient if a caller drops the origin.
    shutil.copy(ROOT / "global.json", work)
    (work / "Http11").mkdir()
    for file in (ROOT / "src/csharp").glob("*.cs"):
        shutil.copy(file, work)
    shutil.copy(ROOT / "src/csharp/Http11/Http11.csproj", work / "Http11")
    writer = work / "ClientWire.cs"
    site = "SelectAuthority(destination, authority)"
    if writer.read_text().count(site) != 1:
        raise ValueError("expected a single client authority selection")
    writer.write_text(writer.read_text().replace(site, "SelectAuthority(null, authority)"))
    subprocess.run(["dotnet", "build", "Http11", "-c", "Release"], cwd=work, check=True)
    changed = work / "Http11/bin/Release/net11.0/Http11.dll"
    try:
        extract(changed)
    except ValueError as error:
        if str(error) != "unexpected forward authority operands":
            raise
    else:
        raise RuntimeError("accepted missing destination in Release caller")
    checks = ROOT / "tests/library/csharp/bin/Release/net11.0"
    if (checks / library.name).read_bytes() != library.read_bytes():
        raise RuntimeError("build the current client checks first")
    for name in ("Checks.dll", "Checks.runtimeconfig.json", "Checks.deps.json"):
        shutil.copy(checks / name, changed.parent)
    choice = next(c for c in cases() if c.target == "http://origin.test")
    try:
        observe(["dotnet", changed.parent / "Checks.dll"], choice)
    except ValueError as error:
        if "request differs" not in str(error):
            raise
    else:
        raise RuntimeError("accepted incorrect Host on the wire")
    print("Both CIL and the socket observer rejected a caller passing null to the same selector.")


def main():
    source = ROOT / "src/rattle/outbound/src/lib.rt"
    rule = "    ensures { proxy ≡ true → star ≡ true → options ≡ true → result ≡ 3 }\n"
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        weak = work / "weak.rt"
        if source.read_text().count(rule) != 1:
            raise ValueError("expected one server-wide OPTIONS clause")
        weak.write_text(source.read_text().replace(rule, ""))
        target = work / "Check.lean"
        full = contract(source, target, "nativeForm")
        partial = contract(weak, target, "withoutStar")
        target.write_text((ROOT / "lean/Forward.lean").read_text() + "\n" + full + partial + """
theorem exactForm (p s o : Bool) (result : Nat) :
    nativeForm p s o result ↔ result = Forward.form p s o := by
  cases p <;> cases s <;> cases o <;> simp [nativeForm, Forward.form]

theorem underSpecified :
    withoutStar true true true 2 ∧ withoutStar true true true 3 ∧
    ¬nativeForm true true true 2 ∧
    Forward.render 2 [] [97] [42] ≠ Forward.render 3 [] [97] [42] := by
  simp [withoutStar, nativeForm, Forward.render, Forward.absolute, Forward.scheme]

#print axioms exactForm
#print axioms underSpecified
""")
        result = subprocess.run(["lean", target], cwd=ROOT, text=True, stdout=subprocess.PIPE)
        print(result.stdout, end="")
        result.check_returncode()
        if "sorryAx" in result.stdout or "exactForm" not in result.stdout or "underSpecified" not in result.stdout:
            raise RuntimeError("missing target-form evidence")
        check_writer(work)


if __name__ == "__main__":
    main()
