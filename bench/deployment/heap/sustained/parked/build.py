"""Isolate the suspended request-line caller and the rest of the exchange."""
import argparse
from pathlib import Path
import subprocess
import textwrap

from bench.csharp.idle_buffers.build import ROOT, build_probe
from bench.csharp.idle_buffers.capacity.build import HERE as APP, build_client

REVISION = "7b391216"
ARMS = ("stock", "lift", "split")


def change(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"review the edit at {before[:60]}")
    return source.replace(before, after)


def variant(source, arm):
    if arm == "stock":
        return source
    # Fill still runs outside RequestLine's incomplete-line catch. The
    # optional empty line does not start a new timeout or consume quota.
    source = change(source, """        // Only EOF before the first byte of a new request is an idle close.
        // Fill leaves buffered bytes untouched, including a pipelined successor.
        if (first) await Fill();
""", "")
    source = change(source, "                if (line.IsEmpty) line = await RequestLine(true);",
                    """                if (line.IsEmpty)
                {
                    await Fill();
                    line = await RequestLine(true);
                }""")
    first = "                var line = await RequestLine(true);"
    if arm == "lift":
        return change(source, first, "                await Fill();\n" + first)

    # Keep the original reservation and cleanup in the post-fill method.
    # The registration has exactly one owner at a time. A failed first
    # read has no pending application, scratch fields or quota debit.
    start = source.index("            bool committed = false;", source.index("async Task Session("))
    clock = source.index("                // RFC 9112 §9.5", start)
    line = source.index(first, clock)
    wait = change(source[clock:line], "using var pendingHead =", "wake =")
    prefix = source[:start] + """            CancellationTokenRegistration wake = default;
            try
            {
""" + wait + """                await Fill();
            }
            catch (Exception ex)
            {
                wake.Dispose();
                if (ex is not (InvalidDataException or Rejection)) throw;
                await WriteError(ex is Rejection r ? r.Status : 400);
                return;
            }
            var next = await ProcessRequest(timeout, createApplication, used, wake);
            if (!next.HasValue) return;
            used = next.Value;
        }
    }

    async ValueTask<uint?> ProcessRequest(CancellationTokenSource timeout,
        Func<ServerApplication> createApplication, uint used, CancellationTokenRegistration wake)
    {
"""
    body = source[start:clock] + "                using var pendingHead = wake;\n" + source[line:]
    body = change(body, "        }\n    }\n}\n", "")
    if body.count("return;") != 5:
        raise ValueError("review the session exits")
    body = change(body.replace("return;", "return null;"), "if (head.Close) return null;",
                  "if (head.Close) return null;\n                return used;")
    return prefix + textwrap.indent(textwrap.dedent(body), "        ") + "    }\n}\n"


def build(work, support):
    archive = subprocess.check_output(["git", "archive", REVISION, "src/csharp", "examples/csharp",
                                       "comparison/boundary/csharp", "Directory.Build.props", "global.json"], cwd=ROOT)
    for name in ARMS:
        root = work / "sources" / name
        root.mkdir(parents=True)
        subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
        server = root / "src/csharp/Server.cs"
        server.write_text(variant(server.read_text(), name))
        for file in ("active", "blood", "rattle", "rattle.verdict", "nginx", "self", "trim", "native"):
            (root / file).symlink_to(support / file)
    build_client(work)
    for name in ARMS:
        root = work / "sources" / name
        subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                        "--disable-build-servers", "-o", root / "jit"], cwd=root, check=True)
        if name != "lift":
            build_probe(work / name, [APP / "Program.cs.in", APP / "Boundary.cs.in"], [], root=root)
            subprocess.run(["dotnet", work / name / "publish/Probe.dll", "check"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("support", type=Path)
    args = parser.parse_args()
    build(args.work.resolve(), args.support.resolve())
