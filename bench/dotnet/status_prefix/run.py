"""Compare the current .NET writer with a single UTF-8 prefix for 200."""
from pathlib import Path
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
            for app in apps.values():
                run.invoke(app, "check")
            return
        out = Path(args[0]).resolve()
        run.measure(apps, out, paired.CASES)
        paired.sockets(work, apps, out)
        paired.replay(out)


if __name__ == "__main__":
    main(sys.argv[1:])
