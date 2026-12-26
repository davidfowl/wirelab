"""Compare a capacity hint with normal List growth using the public server."""
from pathlib import Path
import sys
import tempfile

from bench.dotnet.absolute import report, run

HERE = Path(__file__).resolve().parent
CASES = ("links", "many", "wide", "split")


def candidate(source):
    source = run.change(source, "app.CaptureHeaders ? [] : null",
                        "app.CaptureHeaders ? new(HeaderCapacity()) : null")
    return run.change(source, "sealed partial class Wire\n{", r'''sealed partial class Wire
{
    // Hint only. Never refill, advance or bypass normal field validation.
    int HeaderCapacity()
    {
        var bytes = input.AsSpan(pos, end - pos);
        if (bytes.StartsWith("\r\n"u8)) return 0;
        int stop = bytes.IndexOf("\r\n\r\n"u8);
        return stop < 0 ? 0 : Math.Min(Limits.Fields, 1 + bytes[..stop].Count((byte)'\n'));
    }
''')


def main(args):
    if len(args) != 1:
        raise SystemExit("expected --check, --report or a new output directory")
    if args[0] == "--report":
        return report.report(HERE / "results", CASES)
    with tempfile.TemporaryDirectory() as directory:
        apps = run.prepare(Path(directory).resolve(), checks=HERE / "Check.cs.in",
                           check_type="HeaderChecks", filename="Server.cs", transform=candidate)
        if args[0] == "--check":
            for app in apps.values():
                run.invoke(app, "check")
            return
        out = Path(args[0]).resolve()
        run.measure(apps, out, CASES)
        report.report(out, CASES)


if __name__ == "__main__":
    main(sys.argv[1:])
