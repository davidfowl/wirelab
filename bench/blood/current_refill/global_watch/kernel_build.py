"""Add service.correlate worker marks to the fixed-budget current-main example."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, current_main, marks, service_build


def compile_host(binary):
    original = build.build

    def marked(out, **options):
        options["marked"] = True
        original(out, **options)

    with patch.object(build, "build", marked), patch.object(marks, "marks", service_build.observe):
        current_main.compile_host(binary, fixed=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compile_host(parser.parse_args().binary)
