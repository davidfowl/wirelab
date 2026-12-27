"""Change only the public session's close decision and exercise both applications (#323)."""
import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory

from conformance import continue_pipeline as pipeline, run
from tests.interop import server
from tests.library.consumers import request
from tests.library.separation import EXAMPLES, FIXTURES

ROOT = Path(__file__).resolve().parents[2]


def exchange(address, application, altered, framing, body):
    with socket.create_connection(address, run.TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"POST", b"/echo", framing + b"Expect: 100-continue\r\n"))
        run.equal(run.line(reader), b"HTTP/1.1 100 Continue", "interim response")
        run.equal(run.line(reader), b"", "end of interim response")
        # Neither of the first two requests asks for close. The third makes
        # restarting a separate session when switching routes observable.
        peer.sendall(body + request(b"GET", b"/health") +
                     request(b"POST", b"/echo", b"Content-Length: 1\r\nConnection: close\r\n") + b"z")

        def check(status, data, close):
            fields = run.reply(reader, {"status": status, "length": len(data)}, data)
            connection = [v.lower() for v in fields.get(b"connection", [])]
            if close or connection != [b"keep-alive"]:
                run.equal(connection, [b"close"] if close else [], "connection")

        check(200, pipeline.PAYLOAD, False)
        check(*pipeline.SUCCESSORS[application], altered)
        if not altered:
            check(200, b"z", True)
        run.equal(reader.read(1), b"", "EOF")


def check_pair(language, altered, wire, hello):
    if language == "rattle":
        for binary in (wire, hello):
            if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
                raise ValueError(f"{binary} differs from its verdict")
    (_, port), (_, app_port) = FIXTURES[language], EXAMPLES[language]
    fixture = [str(wire), "serve"] if language == "blood" else [str(wire)]
    for app, command, number in (("fixture", fixture, port), ("hello", [str(hello), str(app_port)], app_port)):
        with server(command, number):
            for name, parts in pipeline.BODIES.items():
                try:
                    exchange((run.HOST, number), app, altered, *parts)
                except (OSError, ValueError) as error:
                    raise AssertionError(f"{language} {app} {name}: {error}") from error
        print(language, app, "fixed and chunked closed on response", 2 if altered else 3)


def change(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError(f"expected one session decision in {path}")
    path.write_text(text.replace(old, new))


def blood(work, altered):
    members = ("src/blood", "examples/blood")
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
    for member in members:
        (work / member).mkdir(parents=True)
        for source in (ROOT / member).glob("[!.]*.blood"):
            shutil.copy(source, work / member)
    if altered:
        change(work / "src/blood/application.blood", "close: i + 1 == options.max_requests,", "close: i + 1 == 2,")
    for folder, binary in zip(members, ("wire", "hello")):
        subprocess.run(["blood", "build", "-o", binary], cwd=work / folder, check=True)
    return work / "src/blood/wire", work / "examples/blood/hello"


def rattle(work, altered):
    # Temporary package in the same Bazel workspace, sharing the pinned toolchain.
    project = ROOT / "src/rattle"
    for folder in ("src", "examples", "proofs", "checks"):
        shutil.copytree(project / folder, work / folder)
    rules = (project / "BUILD.bazel").read_text()
    for crate in project.glob("*/BUILD.bazel"):
        name = crate.parent.name
        if f"//{name}:" in rules:
            shutil.copytree(crate.parent, work / name)
            rules = rules.replace(f"//{name}:", f"//{work.name}/{name}:")
    (work / "BUILD.bazel").write_text(rules)
    if altered:
        change(work / "src/lib.rs", "let close = h.close || index + 1 == self.options.max_requests;",
               "let close = h.close || index + 1 == 2;")
    subprocess.run(["bazel", "--output_user_root=" + os.environ["XDG_CACHE_HOME"] + "/bazel",
                    "--batch", "build", f"//{work.name}:wire", f"//{work.name}:hello"], cwd=project, check=True)
    pair = [project / "bazel-bin" / work.name / name for name in ("wire", "hello")]
    return pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("language", choices=("blood", "rattle"))
    parser.add_argument("mode", choices=("standard", "altered"))
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pair", type=Path, nargs=2, metavar=("WIRE", "HELLO"))
    source.add_argument("--build", action="store_true", help="build both programs in a disposable copy")
    args = parser.parse_args()
    altered = args.mode == "altered"
    if args.pair:
        check_pair(args.language, altered, *(path.resolve() for path in args.pair))
    else:
        native = args.language == "rattle"
        with TemporaryDirectory(prefix="session_", dir=ROOT / "src/rattle" if native else None) as tmp:
            pair = (rattle if native else blood)(Path(tmp), altered)
            check_pair(args.language, altered, *pair)


if __name__ == "__main__":
    main()
