"""Schedule one extra worker before and after stop in the same private build."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .run import HERE, ROOT, check, instrument, require


def run():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        shutil.copytree(ROOT / "src/csharp", work / "src/csharp",
                        ignore=shutil.ignore_patterns("bin", "obj"))
        server = work / "src/csharp/Server.cs"
        loop = "while (!accepting.IsCancellationRequested)"
        instrument(server, [
            ("new IdleSlots(listener, settings.MaxConnections,",
             "new IdleSlots(listener, settings.MaxConnections + 1,"),
            ("new Task[settings.MaxConnections]", "new Task[settings.MaxConnections + 1]"),
            (loop, "if (index == 2) await Extra.Resume.Task; " + loop),
        ])
        with server.open("a") as out:
            out.write("""
public static class Extra
{
    public static readonly TaskCompletionSource Resume = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public static readonly TaskCompletionSource Entered = new(TaskCreationOptions.RunContinuationsAsynchronously);
}
""")
        project = work / HERE.relative_to(ROOT)
        project.mkdir(parents=True)
        shutil.copy(HERE / "Startup.csproj", project)
        source = project / "Program.cs"
        shutil.copy(HERE / "Program.cs", source)
        # Run just one three-peer trial per process. The two ordinary slots
        # hold A and B. Choose which side of stop can run the extra slot.
        instrument(source, [
            ("await Run(mode, length, trial);",
             'if (mode == "slots" && trial == 1) await Run(mode, length, trial);'),
            ('Record("enter", id);',
             'Record("enter", id); if (id == "c1") Extra.Entered.SetResult();'),
            ('if (mode == "slots")\n            {', '''if (mode == "slots")
            {
                if (Environment.GetCommandLineArgs()[1] == "before")
                {
                    Extra.Resume.SetResult();
                    await Extra.Entered.Task.WaitAsync(token);
                }'''),
            ('Record("release");', 'Extra.Resume.TrySetResult(); Record("release");'),
        ])
        subprocess.run(["dotnet", "build", "-c", "Release", "-v:q"], cwd=project, check=True)
        binary = project / "bin/Release/net11.0/Startup.dll"
        for phase in ("after", "before"):
            proc = subprocess.run(["dotnet", binary, phase], cwd=work, text=True,
                                  capture_output=True, timeout=90)
            row = json.loads(proc.stdout)
            require((row["mode"], row["length"], row["trial"]) == ("slots", 1, 1), "wrong schedule")
            if phase == "after":
                require(proc.returncode == 0, proc.stderr)
                check(row, False)
                print("Releasing the extra worker after stop hid it from the public schedule")
            else:
                require(proc.returncode and "too many active handlers: 3" in proc.stderr,
                        proc.stderr or "missed extra worker")
                entered = [e["id"] for e in row["events"] if e["kind"] == "enter"]
                require(row["peak"] == 3 and sorted(entered) == ["a1", "b1", "c1"], "wrong third callback")
                print("Releasing it before stop exposed three simultaneous handlers")


if __name__ == "__main__":
    run()
