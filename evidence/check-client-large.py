"""Check that tests/library/client_large.py rejects a client with a wrong limit for long content.

Each change is made in a copy of one library and must fail the named case. Pass library names
to run only those. Rattle is built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import importlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import client_large

BUILDS = importlib.import_module("evidence.check-client-pool").BUILDS
CS, BL, RS = "src/csharp/", "src/blood/", "src/rattle/src/"
WIRE, CHUNKS, POOL, RATTLE_POOL = CS + "ClientWire.cs", BL + "request_body.blood", BL + "async_pool.blood", RS + "async_pool.rs"
MANY, PADDED = "chunks of one byte", "chunks of one byte with 100 bytes of extension"
SENT, HUGE, LOW = "send chunks of one byte", "more than 4 GiB in one chunk", "a length whose lowest 32 bits are five"
KEPT, HELD = "over 16 MiB kept in memory, in chunks", "over 16 MiB sent from memory"
OVER, SHORT = "one byte over the limit in chunks", "one byte over 16 MiB without a larger limit"
EARN = "let sum = overhead + 16 + 2 * count\n    if sum < MAX_CHUNK_OVERHEAD { sum } else { MAX_CHUNK_OVERHEAD }"
# What is broken, which client is, the case that must fail, the file, its text and the altered text.
CHANGES = {
    "csharp": [
        ("earn nothing for a chunk received", "", MANY, CS + "Server.cs", "if (clientBodyLimit > Limits.BodyBytes)\n", "if (clientBodyLimit < 0)\n"),
        ("earn too much for a chunk received", "", PADDED, CS + "Server.cs", "chunkBudget + 16 + 2 * payloadLeft", "chunkBudget + 200 + 2 * payloadLeft"),
        ("earn nothing for a chunk sent", "", SENT, CS + "ClientUpload.cs", "if (limit > Limits.BodyBytes) overhead =", "if (limit < 0) overhead ="),
        ("keep 32 bits of a chunk size", "", HUGE, CS + "Server.cs", "return (long)n;", "return (uint)n;"),
        ("keep 32 bits of a length", "", LOW, CS + "Response.cs", "        return n;\n    }\n\n", "        return (uint)n;\n    }\n\n"),
        ("give memory the limit of a stream", "", "over 16 MiB kept in memory", WIRE, "? Math.Min(options.MaxResponseBodyBytes, Limits.BodyBytes) :", "? options.MaxResponseBodyBytes :"),
        ("send any amount from memory", "", HELD, WIRE, " || request.Body.Length > Limits.BodyBytes ||", " ||"),
        ("ignore the caller's limit", "", OVER, WIRE, ": options.MaxResponseBodyBytes;", ": Limits.StreamBytes;"),
        ("start with a larger limit", "", MANY + " without a larger limit", CS + "Server.cs", "if (clientBodyLimit > Limits.BodyBytes)\n", "if (clientBodyLimit > 0)\n"),
    ],
    "blood": [
        ("earn nothing for a chunk received", "waiting", MANY, BL + "server.blood", "if req.max_body > MAX_BODY_BYTES && n <= remaining {", "if false {"),
        ("earn nothing for a chunk received", "async", MANY, POOL, "if reply.limit > MAX_BODY_BYTES {", "if false {"),
        ("earn too much for a chunk received", "both", PADDED, CHUNKS, EARN, EARN.replace("+ 16", "+ 200")),
        ("earn nothing for a chunk sent", "waiting", SENT, BL + "client_upload.blood", "if limit > MAX_BODY_BYTES {", "if false {"),
        ("earn nothing for a chunk sent", "async", SENT, POOL, "if job.source.endless {", "if false {"),
        ("keep 32 bits of a chunk size", "both", HUGE, BL + "request.blood", "if n <= MAX_STREAM_BYTES { n = 16*n + digit.to_u64() }", "n = (16*n + digit.to_u64()) % 4294967296"),
        ("keep 32 bits of a length", "both", LOW, BL + "head.blood", "        msg.length = n\n", "        msg.length = n % 4294967296\n"),
        ("give memory the limit of a stream", "both", KEPT, BL + "connection.blood", "if streaming || most < MAX_BODY_BYTES { most } else { MAX_BODY_BYTES }", "most"),
        ("send any amount from memory", "both", HELD, BL + "connection.blood", " || req.body.len() > MAX_BODY_BYTES ||", " ||"),
        ("ignore the caller's limit", "both", OVER, BL + "connection.blood", "let most = options.max_response_body_bytes\n", "let most = MAX_STREAM_BYTES\n"),
    ],
    "rust": [
        ("earn nothing for a chunk received", "both", MANY, RS + "message.rs", "if self.endless {", "if false {"),
        ("earn too much for a chunk received", "both", PADDED, RS + "message.rs", "overhead + 16 + 2 * count", "overhead + 200 + 2 * count"),
        ("earn nothing for a chunk sent", "waiting", SENT, RS + "source.rs", "if self.limit > message::MAX_BODY {", "if false {"),
        ("earn nothing for a chunk sent", "async", SENT, RATTLE_POOL, "if self.endless {", "if false {"),
        ("keep 32 bits of every number", "both", HUGE, RS + "message.rs", "        n = n * base + d;\n", "        n = (n * base + d) as u32 as usize;\n"),
        ("give memory the limit of a stream", "waiting", KEPT, RS + "connection.rs", "if matches!(sink, Sink::Memory(_)) { limit.min(message::MAX_BODY) } else { limit }", "limit"),
        ("give memory the limit of a stream", "async", KEPT, RATTLE_POOL, "{ limit } else { limit.min(message::MAX_BODY) }", "{ limit } else { limit }"),
        ("send any amount from memory", "both", HELD, RS + "connection.rs", " || self.body.len() > message::MAX_BODY\n", "\n"),
        ("ignore the caller's limit", "both", OVER, RS + "message.rs", "== 0 { 0 } else { limit }", "== 0 { 0 } else { MAX_STREAM }"),
    ],
}


def check(name):
    """The number of changes that nobody noticed."""
    missed = 0
    folders, steps, command = BUILDS[name]
    cases = {case[0]: case for case in client_large.CASES}
    with tempfile.TemporaryDirectory(prefix="large.") as folder:
        copy = Path(folder)
        for part in folders:
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns(".blood"))
        shutil.copy(ROOT / "global.json", copy)
        (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
        run = [part if part == "dotnet" else str(copy / part) for part in command]
        clients = {"waiting": [*run, "--large"], "async": [*run, "--async", "--large"]}

        def build():
            for where, step in steps:
                result = subprocess.run(step, cwd=copy / where, capture_output=True, text=True)
                if result.returncode:
                    raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

        build()
        for which in ["waiting"] if name == "csharp" else clients:
            used = list(dict.fromkeys(row[2] for row in CHANGES[name]))
            if found := client_large.failures(clients[which], [cases[case] for case in used]):
                raise SystemExit(f"{name}, {which}, fails unaltered: {found}")
        print(name, "unaltered client passed", flush=True)
        for label, which, case, path, old, new in CHANGES[name]:
            file = copy / path
            text = file.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
            file.write_text(text.replace(old, new))
            build()
            file.write_text(text)
            for each in clients if which == "both" else [which or "waiting"]:
                found, _ = client_large.attempt(clients[each], cases[case])
                missed += not found
                print(f"{name} caught, {label}: {found[:150]}" if found else f"{name}: NOBODY NOTICED: {label}, {each}", flush=True)
    return missed


def main():
    names = sys.argv[1:] or list(CHANGES)
    # Each one builds in a copy of its own.
    with ThreadPoolExecutor(len(names)) as runs:
        raise SystemExit(sum(runs.map(check, names)) != 0)


if __name__ == "__main__":
    main()
