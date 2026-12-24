"""Compile the serial model, reject a dropped write and validate the emitted cases."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

LEAN = Path(__file__).resolve().parents[2] / "lean"


def histories():
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for module in ("PipelineEffects", "EmitPipeline"):
            shutil.copy(LEAN / f"{module}.lean", work)

        def lean(*args):
            return subprocess.run(["lean", *args], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                                  text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)

        proof = lean("-o", "PipelineEffects.olean", "PipelineEffects.lean")
        if proof.returncode or "sorryAx" in proof.stdout or "'PipelineEffects.getAt'" not in proof.stdout:
            raise RuntimeError(proof.stdout)
        print(proof.stdout, end="")

        source = (work / "PipelineEffects.lean").read_text()
        update = "if k = key then some value else s k"
        if source.count(update) != 1:
            raise ValueError("Missing update decision")
        changed = source.replace(update, "if k = key then (s k).or (some value) else s k")
        (work / "KeepOld.lean").write_text(changed)
        control = lean("KeepOld.lean")
        if control.returncode != 1 or not any("'PipelineEffects.getAt'" in line and "sorryAx" in line
                                              for line in control.stdout.splitlines()):
            raise RuntimeError(control.stdout)
        print("Lean rejected keeping the old value on replacement.")
        cases = lean("--run", "EmitPipeline.lean")
        if cases.returncode:
            raise RuntimeError(cases.stdout)
        rows = [json.loads(line) for line in cases.stdout.splitlines()]
        if len(rows) != 16:
            raise ValueError("Expected all 16 key choices")
        return [validate(i, row) for i, row in enumerate(rows)]


def validate(index, row):
    # Reconstruct the inputs and expected replies independently. This also
    # guards against zip truncation and accidentally testing the same key.
    choices = [(index >> bit) & 1 for bit in range(4)]
    keys = [0, 1, *choices, 0, 1]
    methods = ("PUT", "PUT", "PUT", "GET", "PUT", "GET", "GET", "GET")
    result = []
    items = {}
    version = 0
    for method, key, (operation, reply) in zip(methods, keys, row, strict=True):
        data = b""
        if method == "PUT":
            status = 204 if key in items else 201
            data = bytes([version, 13, 10])
            items[key] = data
            version += 1
            expected = b""
        else:
            status, expected = 200, items[key]
        if operation != [method, [[key], list(data)]] or reply != [status, list(expected)]:
            raise ValueError((index, operation, reply))
        result.append((method.encode(), f"/history-{index}-{key}".encode(), data, status, expected))
    return result
