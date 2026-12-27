"""Build a private .NET 11 admission trace. Never patch a shipping source file."""
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DISPATCH = "var response = borrow"
REPLIED = "if (!await response) return;"


def instrument(file, changes):
    source = file.read_text()
    for old, new in changes:
        if source.count(old) != 1:
            raise ValueError(f"expected one {old!r} in {file}")
        source = source.replace(old, new)
    file.write_text(source)


def build(work: Path) -> Path:
    work = work.resolve()
    app = work / "examples/csharp"
    library = work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    for folder in (app, library):
        shutil.copytree(ROOT / folder.relative_to(work), folder,
                        ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(HERE / "Trace.cs", library / "Http11")
    instrument(library / "IdleSlots.cs", [
        ("internal Socket? Peer;", "internal Socket? Peer;\n        internal required AdmissionTrace Trace;"),
        ("slots[index] = new(stamps, this);", "slots[index] = new(stamps, this) { Trace = new AdmissionTrace(index) };"),
        ("using (read) read!.Cancel();", "Trace.Retire();\n            using (read) read!.Cancel();"),
        ("bool HasWaiter() => Volatile.Read(ref taken) == capacity && listener.Poll(0, SelectMode.SelectRead);",
         """bool HasWaiter(bool trace = false)
    {
        if (Volatile.Read(ref taken) != capacity) return false;
        bool queued = listener.Poll(0, SelectMode.SelectRead);
        if (trace) AdmissionTrace.Watch(queued);
        return queued;
    }"""),
        ("if (HasWaiter()) CloseLongestIdle();",
         """if (HasWaiter(trace: true))
                {
                    await AdmissionTrace.BeforeRetirement();
                    CloseLongestIdle();
                    AdmissionTrace.Scanned();
                }"""),
    ])
    instrument(library / "Server.cs", [
        ("try { await Serve(accepted); }", "slot.Trace.Accept(accepted);\n                try { await Serve(accepted); }"),
        ("idle.Release(slot);", """await slot.Trace.BeforeRelease();
                        idle.Release(slot);
                        await slot.Trace.Released();"""),
        (DISPATCH, 'idleSlot?.Trace.Mark("respond");\n                ' + DISPATCH),
        (REPLIED, REPLIED + '\n                idleSlot?.Trace.Mark("replied");'),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300)
    return app / "bin/Release/net11.0/Example.dll"
