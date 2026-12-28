"""A ninth slot should be observable only when admission has spare byte credit."""
from contextlib import ExitStack
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..credit.capture import MIB, PEERS, builds, command, connect, finish, head, reply, require, retained, session
from .capture import BIN, HERE


def check(folder, mode, extra_slot):
    with session(MIB, folder, mode) as (proc, ids, _clock):
        # Observe the slot before the first payload byte or any handler return.
        with ExitStack() as stack:
            for i in range(1, PEERS + 1):
                _, reader = stack.enter_context(connect(head(i, MIB, "fixed", "/upload?")))
                reply(reader, {"status": 100})
            free = command(proc, "sample")["free"]
            require(free == (0 if mode == "buffered" else PEERS * MIB), "unexpected credit")
            with connect(head(1, 1, "fixed", "/upload?")) as (peer, reader):
                if mode == "streaming" and extra_slot:
                    reply(reader, {"status": 100})
                    peer.sendall(b"\x01")
                    finish(peer, reader, 400)  # The application requires exactly 1 MiB.
                    status = 100
                else:
                    status = finish(peer, reader, 503)
        retained.drained(ids)
        require(command(proc, "sample")["free"] == PEERS * MIB, "credit after disconnects")
        print(mode, "slots", PEERS + int(extra_slot), "first response", status)


def wrong_content(mode):
    # Valid HTTP bodies that fail the application's size or byte predicate.
    with session(MIB, BIN, mode) as (proc, ids, _clock):
        prefix = b"\x01" * (MIB - 1)
        for encoding in ("fixed", "chunked"):
            for payload in (prefix, prefix + b"\x02"):
                with connect(head(1, len(payload), encoding, "/upload?")) as (peer, reader):
                    reply(reader, {"status": 100})
                    if encoding == "chunked":
                        peer.sendall(f"{len(payload):x}\r\n".encode("ascii"))
                    peer.sendall(payload)
                    if encoding == "chunked":
                        peer.sendall(b"\r\n0\r\n\r\n")
                    finish(peer, reader, 400)
                retained.drained(ids)
                sample = command(proc, "sample")
                require(sample["free"] == PEERS * MIB and sample["handlers"] == 0, "validation gate")
        print(mode, "rejected short content and wrong last byte for both encodings")


def control(work):
    root = HERE.parents[3]
    for name in ("Directory.Build.props", "global.json"):
        shutil.copy(root / name, work)
    project = (HERE / "Credit.csproj").read_text()
    (work / "Credit.csproj").write_text(project.replace("../../../../src/", f"{root}/src/"))
    source = (HERE / "Program.cs").read_text()
    limit = "maxConcurrentRequests: Peers"
    require(source.count(limit) == 2, "expected two endpoint declarations")
    (work / "Program.cs").write_text(source.replace(limit, limit + " + 1"))
    subprocess.run(["dotnet", "build", "Credit.csproj", "-c", "Release", "--no-dependencies",
                    "--disable-build-servers"], cwd=work, check=True)
    folder = work / "bin/Release/net11.0"
    pins = builds(folder)
    require(pins["Credit.dll"] != builds(BIN)["Credit.dll"], "unchanged application")
    require(builds(BIN) | {"Credit.dll": pins["Credit.dll"]} == pins, "library or runtime changed")
    for mode in ("buffered", "streaming"):
        wrong_content(mode)
        check(BIN, mode, False)
        check(folder, mode, True)


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        control(Path(work))
