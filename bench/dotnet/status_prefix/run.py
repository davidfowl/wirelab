"""Compare the current .NET writer with a single UTF-8 prefix for 200."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from bench.dotnet.absolute import run
from bench.dotnet.header_capacity.single import run as paired

HERE = Path(__file__).resolve().parent
STOCK = r'''            Append("HTTP/1.1 "u8);
            Number(status);
            Append(status == 200 ? " OK\r\nDate: "u8 : " \r\nDate: "u8);'''
LITERAL = r'''            if (status == 200)
                Append("HTTP/1.1 200 OK\r\nDate: "u8);
            else
            {
                Append("HTTP/1.1 "u8);
                Number(status);
                Append(" \r\nDate: "u8);
            }'''


def controls(work, apps):
    for app in apps.values():
        run.invoke(app, "check")
    lib = work / "src/csharp"
    path = lib / "ResponseBuffer.cs"
    original = path.read_text()
    for status, old, new in ((200, "200 OK", "200 Ok"), (201, r'" \r\nDate: "', r'"\r\nDate: "')):
        path.write_text(run.change(original, LITERAL, run.change(LITERAL, old, new)))
        build = run.build(lib / "Http11")
        probe = apps["span"]
        shutil.copy(build / "Http11.dll", probe)
        result = subprocess.run(["dotnet", run.DRIVER, "check"], cwd=probe, timeout=60,
                                text=True, capture_output=True)
        reason = f"InvalidDataException: Wrong status prefix for {status}"
        if not result.returncode or reason not in result.stderr:
            raise ValueError(f"expected {reason}, got {result.stderr}")
        print("Rejected", status, "control", flush=True)


def main(args):
    if not __debug__:
        raise RuntimeError("enable assertions for the loopback checks")
    if len(args) != 1:
        raise SystemExit("expected --check, --report or a new output directory")
    if args == ["--report"]:
        return paired.replay(HERE / "results")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory).resolve()
        apps = run.prepare(work, checks=HERE / "Check.cs.in", check_type="PrefixChecks",
                           filename="ResponseBuffer.cs", transform=lambda s: run.change(s, STOCK, LITERAL))
        if args == ["--check"]:
            return controls(work, apps)
        out = Path(args[0]).resolve()
        run.measure(apps, out, paired.CASES)
        paired.sockets(work, apps, out)
        paired.replay(out)


if __name__ == "__main__":
    main(sys.argv[1:])
