"""Compare two FullOpts methods from the in-memory client. Keep only counts."""
import argparse
import csv
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from .local import sample, CASES

METHODS = {
    "SendCoreAsync.MoveNext": r"Http11\.ClientConnection\+<SendCoreAsync>d__\d+:MoveNext\(",
    "FieldName": r"Wire:FieldName\(",
}
COLUMNS = ("build", "method", "code_bytes", "newsfast", "options_ctor", "ascii_compare", "normalize")


def extract(listing, build):
    blocks = listing.split("; Assembly listing for method ")[1:]
    for name, pattern in METHODS.items():
        block, = (b for b in blocks if re.match(pattern, b) and b.splitlines()[0].endswith("(FullOpts)"))
        size, = re.findall(r"; Total bytes of code (\d+)", block)
        calls = [line for line in block.splitlines() if line.strip().startswith("call ")]
        symbols = ("CORINFO_HELP_NEWSFAST", "Http11.ServerOptions:.ctor(",
                   "System.Text.Ascii:EqualsIgnoreCase", "Wire:NormalizeName(")
        yield build, name, int(size), *(sum(s in call for call in calls) for s in symbols)


def capture(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    with TemporaryDirectory() as tmp:
        for build in ("before", "both"):
            listing = Path(tmp) / build
            sample(root, build, *CASES[0], listing=listing)
            writer.writerows(extract(listing.read_text(), build))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    capture(parser.parse_args().root.resolve())
