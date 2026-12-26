"""Report pre-optimization IR shape and run the unchanged extraction checks.

Any failed extraction gives a nonzero exit, including on the classification
experiments. These counts cannot replace a check of the caller or a proof.
"""
from contextlib import redirect_stdout
import csv
from pathlib import Path
import re
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

from verification.blood_grant import definitions
from verification.blood_ir import extract
from .run import build, BUILDS


def counts(modules, method):
    pattern = rf"^define [^\n]*@blood\$wire_wire\.({method}_[a-f0-9]+)\$"
    names = {name for text in modules.values() for name in re.findall(pattern, text, re.M)}
    symbol, _ = definitions(modules, "field_name_byte")
    call = "call fastcc i8 @blood$wire_wire.field_name_byte$" + symbol + "("
    sites = 0
    for name in names:
        _, bodies = definitions(modules, name)
        count, = {body[0].count(call) for body in bodies}
        sites += count
    return len(names), sites


def inspect(root, work, trial, trailer):
    build.prepare(root, work, trial)
    folder = work / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", folder],
                   cwd=work / "src/blood", check=True, stdout=sys.stderr)
    modules = {p: p.read_text() for p in folder.glob("*.ll")}
    row = [trial, *counts(modules, "parse_field"), *counts(modules, "parse_parts")]
    with redirect_stdout(sys.stderr):
        extract(folder, work / "BloodBytes.lean")
        try:
            trailer(modules)
        except ValueError as error:
            if not str(error).startswith("Expected two parse_field specializations"):
                raise
            print(trial, error)
            return [*row, "rejected"]
    return [*row, "accepted"]


if __name__ == "__main__":
    root = Path.cwd()
    trailer = runpy.run_path(str(root / "evidence/check-trailer-observation.py"))["extract"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "parse_field", "field_sites", "parse_parts", "parts_sites", "trailer_extractor"])
    failed = False
    for trial in BUILDS:
        with TemporaryDirectory() as tmp:
            row = inspect(root, Path(tmp), trial, trailer)
            writer.writerow(row)
            failed |= row[-1] == "rejected"
    sys.exit(int(failed))
