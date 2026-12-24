"""Check Blood field-name IR and trailer publication against the segmented reader."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_grant import compare, definitions, number


def extract(modules):
    symbol, bodies = definitions(modules, "field_name_byte")
    constants = {
        "LOW": number(bodies[0], r"icmp uge i8 %r_1, (\d+)", 8),
        "HIGH": number(bodies[0], r"icmp ule i8 %r_4, (\d+)", 8),
        "DELTA": number(bodies[0], r"add nuw i8 %r_7, (\d+)", 8),
    }
    for body in bodies:
        compare("field_name_byte", body, constants)
    # Require the same helper in the request/trailer and response paths.
    # This checks the call sites, without inferring facts about control flow.
    call = "call fastcc i8 @blood$wire_wire.field_name_byte$" + symbol + "("
    # parse_field is specialized for Buffered and Fixture. Both must use
    # the same normalizer when capturing a name and when storing a trailer.
    pattern = r"^define [^\n]*@blood\$wire_wire\.(parse_field_[a-f0-9]+)\$"
    parsers = {name for text in modules.values() for name in re.findall(pattern, text, re.M)}
    if len(parsers) != 2:
        raise ValueError(f"Expected two parse_field specializations, got {parsers}")
    for helper in [*sorted(parsers), "collect_field"]:
        count = 1 if helper == "collect_field" else 2
        _, callers = definitions(modules, helper)
        if any(m[0].count(call) != count for m in callers):
            raise ValueError(f"Expected {count} field_name_byte calls in {helper}")
    collector, _ = definitions(modules, "collect_field")
    capture = "call fastcc i8 @blood$wire_wire.collect_field$" + collector + "("
    for parser in ("reply_field", "switch_field"):
        _, callers = definitions(modules, parser)
        if any(m[0].count(capture) != 1 for m in callers):
            raise ValueError(f"Missing shared field capture in {parser}")
    return "".join(f"def FieldNameBytes.{key.lower()} : Nat := {value}\n"
                   for key, value in constants.items())


def check_sections(tmp, env):
    source = (ROOT / "lean/ResponseSections.lean").read_text()
    site = "⟨headers, body, trailers⟩"
    if source.count(site) != 1:
        raise ValueError("Missing response publication site")
    for merged in (False, True):
        variant = source.replace(site, "⟨headers ++ trailers, body, []⟩") if merged else source
        (tmp / "ResponseSections.lean").write_text(variant)
        result = subprocess.run(["lean", "ResponseSections.lean"], env=env, cwd=tmp,
                                text=True, capture_output=True, timeout=90)
        output = result.stdout + result.stderr
        if result.returncode != int(merged):
            raise ValueError(output[:2000])
        for theorem in ("append", "segmentation", "complete", "everyCut", "ambiguous"):
            lines = [line for line in output.splitlines() if f"'ResponseSections.{theorem}'" in line]
            if len(lines) != 1 or ("sorryAx" in lines[0]) != (merged and theorem == "complete"):
                raise ValueError(output[:2000])
        if merged:
            print("Lean rejected merging trailers into headers. Segmentation and EOF checks survived.")
        else:
            print(output, end="")


def check(tmp, prebuilt):
    env = dict(os.environ, LEAN_PATH=str(tmp))
    if prebuilt:
        env["LEAN_PATH"] += os.pathsep + os.environ["LEAN_PATH"]
    else:
        for name in ("Chunks", "ChunkSafety", "Writes", "Trailers", "TrailerPairs",
                     "TrailerBody", "InterruptedTrailers", "SegmentedTrailers"):
            shutil.copy(ROOT / "lean" / f"{name}.lean", tmp)
            subprocess.run(["lean", "-o", f"{name}.olean", f"{name}.lean"],
                           cwd=tmp, env=env, check=True)


    shutil.copy(ROOT / "lean/FieldValue.lean", tmp)
    subprocess.run(["lean", "-o", "FieldValue.olean", "FieldValue.lean"], cwd=tmp, env=env, check=True)
    check_sections(tmp, env)
    src = tmp / "src"
    src.mkdir()
    for p in (ROOT / "src/blood").glob("[!.]*.blood"):
        shutil.copy(p, src)
    folder = tmp / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", folder], cwd=src, check=True)
    modules = {p: p.read_text() for p in folder.glob("*.ll")}
    proof = (ROOT / "lean/TrailerObservation.lean").read_text()

    def verify(ir, source, defect=None):
        (tmp / "FieldNameBytes.lean").write_text(extract(ir))
        subprocess.run(["lean", "-o", "FieldNameBytes.olean", "FieldNameBytes.lean"],
                       env=env, cwd=tmp, check=True)
        (tmp / "TrailerObservation.lean").write_text(source)
        result = subprocess.run(["lean", "TrailerObservation.lean"], env=env, cwd=tmp,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        if defect:
            if result.returncode != 1 or not any(
                f"'TrailerObservation.{defect}'" in line and "sorryAx" in line
                for line in output.splitlines()
            ):
                raise ValueError(output[:2000])
        else:
            for theorem in ("correct", "name", "ordered", "complete", "incomplete", "signaled"):
                if result.returncode or "sorryAx" in output or f"'TrailerObservation.{theorem}'" not in output:
                    raise ValueError(output[:2000])
            print(output, end="")

    verify(modules, proof)
    site = "let trailers ← fs.mapM capture"
    if proof.count(site) != 1:
        raise ValueError("Missing trailer publication site")
    verify(modules, proof.replace(site, "let trailers ← (_headers ++ fs).mapM capture"), "complete")
    print("Lean rejected merging headers into the trailer section.")
    _, bodies = definitions(modules, "field_name_byte")
    changed = modules.copy()
    for body in bodies:
        for path, text in changed.items():
            if body[0] in text:
                changed[path] = text.replace(body[0], body[0].replace("icmp ule i8 %r_4, 90",
                                                                     "icmp ule i8 %r_4, 89"))
    if changed == modules:
        raise ValueError("Missing upper bound in Blood IR")
    verify(changed, proof, "correct")
    print("Lean rejected excluding Z from the Blood lowercase range.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prebuilt", action="store_true", help="Use SegmentedTrailers on LEAN_PATH")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), args.prebuilt)
