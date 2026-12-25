"""Run the same hosted-connection probe against four pinned HTTP libraries."""
import argparse
import csv
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE.parent))
from run import build, launch, replace

REVISIONS = {
    "base": "4f00d09ad00713b3cf3cfa25a00dfc4aee90aeb7",
    "budget": "78928ca4123f36f9a1091cddc45c392875c594f8",
    "lifetime": "187b9b281b50c9e420f1e3eb8f30c7826f4f55d0",
    "candidate": "8eb2304977d769fe22cd57bb6c940aed1ac88ceb",
}


def prepare(folder):
    shutil.copy(HERE / "Hosted.cs.in", folder / "Hosted.cs")
    path = folder / "Program.cs"
    path.write_text(replace(path.read_text(), "    RequestProbe.Run();", "    RequestProbe.Hosted();"))
    path = folder / "RequestProbe.cs"
    text = replace(path.read_text(), "sealed class RequestProbe", "sealed partial class RequestProbe")
    text = replace(text, "++replies != 1", "++replies > batch")
    text = replace(text, "ResponseFields(buffer.Span, true)", "ResponseFields(buffer.Span, replies == batch)")
    # Only present another request once its predecessor's response has passed validation.
    path.write_text(replace(text, "return ValueTask.CompletedTask;",
                            "cursor = 0;\n        return ValueTask.CompletedTask;"))


def measure(work, revisions, *, prepare_library=None, filename="samples.csv"):
    work.mkdir(exist_ok=True)
    build(work, prepare, revisions, prepare_library=prepare_library)
    with (work / filename).open("x") as output:
        writer = None
        for trial in range(1, 4):
            for name in revisions:
                for sample in launch(work, name, "off", "all"):
                    row = dict(trial=trial, build=name, **sample)
                    if writer is None:
                        writer = csv.DictWriter(output, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                output.flush()
                print(trial, name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="empty directory for isolated builds and samples.csv")
    work = parser.parse_args().work
    measure(work, REVISIONS)
