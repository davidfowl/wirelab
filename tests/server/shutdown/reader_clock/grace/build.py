"""Build three disposable adapters with the original Checks entry point."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from tests.server.admission.probe import ROOT, instrument
from .. import build as reader

CLOCK = Path(reader.__file__).with_name("Clock.cs")
APP = Path("tests/library/csharp")


def complete_adapter(library, app):
    # #277 used a smaller entry point. Restore all ordinary adapter code
    # except the instrumented ShutdownProbe, including --shutdown parsing.
    for src in (ROOT / APP).glob("*.cs"):
        if src.name != "ShutdownProbe.cs":
            shutil.copy(src, app)
    instrument(app / "ShutdownProbe.cs", [
        ("ReaderClock.Dump(", 'if (Environment.GetEnvironmentVariable("WIRELAB_DUMP") == "1") ReaderClock.Dump(')
    ])


def build(work, kind):
    if kind == "trace":
        return reader.build(work, before_build=complete_adapter)
    if kind not in ("plain", "wrapper"):
        raise ValueError(kind)
    work.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", work)
    for folder in (APP, Path("src/csharp")):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    if kind == "wrapper":
        # Leave both deadline implementations and their Change calls in place.
        # Only the two timer providers differ from the plain build.
        library = work / "src/csharp"
        shutil.copy(CLOCK, library / "Http11")
        # No arm stamps in this variant. Keep warnings-as-errors enabled.
        instrument(library / "Http11/Clock.cs", [
            ("internal long Arm, Armed;", "internal long Arm = 0, Armed = 0;")
        ])
        instrument(library / "Application.cs", [
            ("new CancellationTokenSource(Timeout.InfiniteTimeSpan, settings.TimeProvider);",
             "new CancellationTokenSource(Timeout.InfiniteTimeSpan, new ReaderClock());")
        ])
        instrument(library / "Server.cs", [
            ("await using var deadline = new GraceDeadline(settings.TimeProvider);",
             "await using var deadline = new GraceDeadline(ReaderClock.Grace);")
        ])
    return reader.compile_adapter(work / APP)


def adapters(root):
    kinds = ("plain", "wrapper", "trace")
    with ThreadPoolExecutor(max_workers=len(kinds)) as pool:
        return dict(zip(kinds, pool.map(lambda kind: build(root / kind, kind), kinds)))


if __name__ == "__main__":
    from . import detail
    with TemporaryDirectory() as tmp:
        adapters(Path(tmp))
        detail.build(Path(tmp) / "detail")
