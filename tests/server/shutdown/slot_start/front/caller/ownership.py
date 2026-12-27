"""Run existing failure, rollback and held-slot checks from a scheduled caller."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from ... import run

project = run.project
CASES = (("Live", "async"), ("Join", "async"), ("Join", "async-skip"))


def host(root, name, reference=""):
    app = project(root, name, reference)
    if name == "Live":
        run.instrument(app.with_suffix(".cs"), [
            ("""Task Start(RequestHandler handle, CancellationToken stop) => graceful
            ? HttpServer.ListenGracefullyAsync(listener, options, handle, stop)
            : HttpServer.ListenAsync(listener, options, handle, stop);""",
             """Task Start(RequestHandler handle, CancellationToken stop)
        {
            Task Launch()
            {
                Require(Thread.CurrentThread.IsThreadPoolThread, "wrong caller");
                return graceful
                    ? HttpServer.ListenGracefullyAsync(listener, options, handle, stop)
                    : HttpServer.ListenAsync(listener, options, handle, stop);
            }
            return Task.Factory.StartNew(Launch, CancellationToken.None,
                TaskCreationOptions.DenyChildAttach, TaskScheduler.Default).GetAwaiter().GetResult();
        }""")
        ])
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    for probe, arm in CASES:
        tree = args.folder.resolve() / f"{probe}-{arm}"
        if args.build:
            with patch.object(run, "project", host):
                print(run.build(tree, probe, arm), flush=True)
        else:
            binary = tree / "Live/bin/Release/net11.0/Live.dll"
            print(probe, arm, flush=True)
            subprocess.run(["dotnet", binary, arm, probe], timeout=180, check=True)
