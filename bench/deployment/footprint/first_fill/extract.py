"""Diagnose the existing JIT proof links. Exit 1 for the known inline gaps."""
import argparse
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from verification import body, eof_path, head_path, head_reads, request_line


def inspect(dll, out):
    session = body.Body(dll)
    print(dll, sha256(dll.read_bytes()).hexdigest())
    # Extraction succeeds even if HeadEOF.idle would lose its first wait.
    head = out / "HeadBytes.lean"
    head_path.extract(body.INSPECT, dll, head)
    lines = head.read_text().splitlines()
    if not {"def startArg : Nat := 23", "def retryArg : Nat := 23", "def fieldArg : Nat := 22"} <= set(lines):
        raise ValueError("request-line argument changed")
    waits = head_path.waits(session)
    for site, flag in zip(("start", "retry", "field"), waits, strict=True):
        if f"def {site}Waits : Bool := {str(flag).lower()}" not in lines:
            raise ValueError("extracted wait flags changed")
    gaps = {}
    if waits != [True, True, False]:
        gaps["HeadEOF"] = f"waits {waits}"
    request_line.check_caller(request_line.read(dll, "ParseRequestLine"), session)
    print("request_line.check_caller OK")
    for name, check in (
        ("EOFIL", lambda: eof_path.extract(dll, out / "EOFBytes.lean")),
        ("HeadPaths", lambda: head_reads.graph(session)),
    ):
        try:
            check()
        except ValueError as error:
            gaps[name] = str(error)
    for name, reason in gaps.items():
        print(f"BLOCKED {name}: {reason}")
    return gaps


def main(work):
    expected = {
        "HeadEOF": "waits [False, True, False]",
        "EOFIL": "too many values to unpack (expected 2)",
        "HeadPaths": "Session calls Arrive, which may read input",
    }
    with TemporaryDirectory() as tmp:
        for arm in ("stock", "inline"):
            gaps = inspect(work / arm / "jit/Http11.dll", Path(tmp))
            if gaps != (expected if arm == "inline" else {}):
                raise ValueError(f"review changed {arm} extraction results: {gaps}")
            if not gaps:
                print("stock: all four extraction checks passed")
    raise SystemExit("inline: proof links blocked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    try:
        main(parser.parse_args().work)
    except ValueError as error:
        parser.error(str(error))
