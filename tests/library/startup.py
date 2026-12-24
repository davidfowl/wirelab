"""Verify listener startup failures, immediate retries and graceful restarts."""
import argparse
from pathlib import Path
import resource
import socket
import subprocess
import sys

from tests.library.consumers import EXAMPLES, HELLO
from tests.library.handlers import APPS

# The portable shutdown adapter imports its sibling run.py as a script.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "conformance"))
from run import HOST, TIMEOUT, child, endpoint, equal, fetch, reply
from shutdown import schedule


def conflict(command, graceful, language):
    # Keep the port and the control pipe open until the failed host exits.
    # Closing stdin could turn a host waiting for commands into a false pass.
    with socket.socket() as owner:
        owner.bind((HOST, 0))
        owner.listen()
        port = owner.getsockname()[1]
        args = [*command, str(port)]
        if graceful:
            args.append("5000")  # Same grace as shutdown.held.finish.
        with child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                   stderr=subprocess.PIPE) as proc, proc.stdin, proc.stderr:
            result = proc.wait(TIMEOUT)
            error = proc.stderr.read()
            if result != 1:
                raise ValueError(f"{language} expected exit 1 on bind conflict, got {result}, stderr {error[:256]!r}")
            equal(proc.stdout.read(), b"", "output before bind")
            if language == "csharp":
                equal(error.strip(), f"Port {port} is already in use.".encode(), "bind diagnostic")
    return port


def check(language):
    example = EXAMPLES[language][0]
    adapter = [*APPS[language][0], "--shutdown"]
    if language == "rattle":
        for binary in (Path(example[0]), Path(adapter[0])):
            if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
                raise ValueError(f"{binary} differs from its native verdict")

    port = conflict(example, False, language)
    with endpoint(example, port) as address:
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(fetch(b"/", close=True))
            reply(reader, {"status": 200, "length": len(HELLO), "fields": {"connection": "close"}}, HELLO)
            equal(reader.read(1), b"", "example EOF")
    print(language, "ordinary listener rejected occupied port and served GET on immediate retry")

    port = conflict(adapter, True, language)
    schedule(adapter, "held", expire=False, port=port)
    print(language, "graceful listener rejected occupied port, drained on retry and restarted in process")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", help="csharp, blood or rattle")
    args = parser.parse_args()
    if set(args.languages) - EXAMPLES.keys():
        parser.error("expected csharp, blood or rattle")
    # A regression to an unhandled .NET exception must fail without a core dump.
    resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
    for language in args.languages or EXAMPLES:
        check(language)
