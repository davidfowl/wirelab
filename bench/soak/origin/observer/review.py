"""Check retained RC10 and RC12 results offline. Never edit inputs or award a pass."""
import argparse
import gzip
from collections import deque
from hashlib import file_digest, sha256
from importlib import import_module
from io import BytesIO
import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from evidence.server_build import trial
from evidence.server_build.b9923a21.review import guest
from evidence.server_build.d51511ae.rollout.run import RC12
from scripts.azure import watch
from . import rollup

replay = import_module("evidence.server_build.b9923a21.rollout.replay")
run = replay.run
# GitHub artifact digest, then the collection job's digest of results.tgz.
CASES = [
    (18388774816, "17dc623b2c3d27b1de9788cca6ca2543c72ca5c8", 1,
     "724c2923c3f25dcbfdb5368dad7247429929630a5017a61f53f5d409985899df",
     "acb16fc1c7bfb191c582fc239215f9061c7e56d2ce8cbec37aff519dfed61321"),
    (18390774970, "9896414db2b47db44d8e55ba693f270f177418b0", 0,
     "5f5ffb1039256ddfb3ce6a34ae7d42d3cef97fd3ec9cfa7362fbaac29366e200",
     "dc4ce9b67e3a14934405cfced7933f6cbe429233f190a8b9a6f90b2d52d35c33"),
]
DIAGNOSTIC = (18392689831, "01de26cfd7ebd188fbbddced146eb191502fe39a", 0,
              "ead72c2338df0599a601d123db2788300095a207bab954853fb039d708981da2",
              "a5ba4d386264d69789b5cfe7e531a318a2c7cdf4785604da785e251083261938")
STRICT = (18416831969, "e9b138a582bce39a46d8647707138f38f320744f", 1,
          "414bd9ac362e2a815fad3e15d652c7db600f468a5321d931dd86c64c22cceafe",
          "02829795780abf315f4a9cb305acb375c3676af04d7894156297d5a30eba26f2")


def verify(data, digest):
    if sha256(data).hexdigest() != digest:
        raise ValueError("archive digest mismatch")


def bundle_bytes(folder, artifact, outer, inner):
    data = (folder / f"{artifact}.zip").read_bytes()
    verify(data, outer)
    with ZipFile(BytesIO(data)) as archive:
        bundle = archive.read("results.tgz")
    verify(bundle, inner)
    return bundle


def receipt(tar, mode, harness, revision, status):
    recorded = tar.extractfile("./receipt").read().decode().split()
    if (recorded != [mode, harness, revision, str(status)]
            or int(tar.extractfile("./exit.txt").read()) != status):
        raise ValueError("unexpected receipt or guest exit")


def strict_failure(folder):
    artifact, commit, status, outer, inner = STRICT
    bundle = bundle_bytes(folder, artifact, outer, inner)
    with tarfile.open(fileobj=BytesIO(bundle)) as tar:
        receipt(tar, "verify", commit, run.RC10, status)
        # Keep the original failure private. Check its stage without printing logs.
        log = tar.extractfile("./verify.log").read()
        if (b"ThreadSanitizer: unexpected memory mapping" not in log or b"FAIL thread" not in log
                or {"./Http11.dll", "./strict.sha256"}.intersection(tar.getnames())):
            raise ValueError("different strict failure")
    print(f"Artifact {artifact}, recorded exit {status}: TSan startup failed before the strict DLL")


# Each frozen native script has its own predicted guest-path library.
# A changed guest needs review. Never substitute the measured library for its DLL.
NATIVE_SHA = "373f404a65079c393436391969795825c3af74f65d30e74c4850c3f8eb7d463c"
GUEST_DLL = "72228ae8479d7a52a918cd1347f6725b97b4d38172249e11d8bd317c92a42dab"
RC12_NATIVE_SHA = "b055d864fec7acbe3a8f974e6a52cd687369d75cd0c6ccd0319d9bf16a14e4ce"
RC12_DLL = "ede806929963be0dd44f4549725c963eb15309013426c03431c55c71a42045e2"


def dotnet_header(lines):
    return (len(lines) >= 3 and lines[0] == b"11.0.101"
            and lines[1].startswith(b"Microsoft.AspNetCore.App 11.0.1 [")
            and lines[2].startswith(b"Microsoft.NETCore.App 11.0.1 ["))


def c17_results(machine, log, harness, revision):
    script = RC12_NATIVE_SHA if revision == RC12 else NATIVE_SHA
    lines = machine.decode().splitlines()
    if (len(lines) < 10 or lines[:2] != ["azure-verify", harness]
            or sum(line.split() == ["CPU(s):", "8"] for line in lines) != 1
            or lines.count(revision) != 1):
        raise ValueError("different guest, controller or revision")
    index = lines.index(revision)
    if (len(lines) <= index + 2 or lines[index + 1] != script + "  verify.sh"
            or not dotnet_header(machine.splitlines()[index + 4:])
            or not re.fullmatch(r"[0-9a-f]{64}  [.][.]/[.]tools/rattle/rattle/build/rattle", lines[index + 2])):
        raise ValueError("different native script or missing Rattle identity")
    c17 = log.decode().splitlines()
    if (len(c17) < 8 or c17[:2] != [revision, lines[2]] or not c17[2].startswith("Ubuntu clang version 19.")):
        raise ValueError("different C17 source, kernel or compiler")
    hashes = []
    for suffix in ("/usr/bin/clang-19", "/libclang_rt.tsan-x86_64.a"):
        matches = [line.split("  ")[0] for line in c17 if line.endswith(suffix)]
        if len(matches) != 1 or not re.fullmatch("[a-f0-9]{64}", matches[0]):
            raise ValueError("missing compiler or TSan archive hash")
        hashes.append(matches[0])
    expected = []
    for mode in ("release", "address", "undefined", "thread"):
        expected.extend([f"Checking C17 quiet sockets and IPv6 admission ({mode})",
                         "quiet seat 80 bytes, active session 211928 bytes, one spare per worker",
                         "IPv4 mapping, IPv6 /64 and live loopback admission passed", f"PASS {mode}"])
    if c17[-len(expected):] != expected or any(
            line.startswith(("PASS ", "FAIL ", "Checking C17")) for line in c17[:-len(expected)]):
        raise ValueError("incomplete or repeated C17 mode")
    return (c17[2].encode(), lines[index + 2].encode()), hashes


# The RC12 suite checks the upload pool, reply deadlines (JIT and AOT)
# and live and store samples before the quiet-worker controls. The latter
# use rustc, not the native Rattle artifact checked by the wire milestone.
UPLOAD = b"Upload blocks checked."
REPLY = b"Reply end: a whole reply ends in order at its deadline, and a short one is reset."
SAMPLES = [library + b" " + case for pair in ((b"abandoned", b"finished"), (b"memory", b"file"))
           for library in (b"csharp", b"blood", b"rattle") for case in pair]
AOT = b"native programs started"
QUIET = [b"blood: caught keep the worker", b"rattle: caught keep the worker"]


def rc12_mark(line):
    if line in (UPLOAD, REPLY):
        return line
    if line.startswith(AOT):
        if not re.fullmatch(rb"native programs started [1-9]\d* times", line):
            raise ValueError("missing native launches")
        return AOT
    label, _, detail = line.partition(b": ")
    if label in SAMPLES:
        pattern = rb"\d+ bytes in full" if label.endswith(b" finished") else rb"\d+ unsent bytes gone after \d+\.\d{2} s"
        if not re.fullmatch(pattern, detail):
            raise ValueError("unexpected live or store outcome")
        return label
    for mark in QUIET:
        if line.startswith(mark + b": ") and len(line) > len(mark) + 2:
            return mark


def native_results(stream, revision):
    # The last four lines of verify.sh native come from ResponseFieldScan.lean.
    # The Frama-C version sometimes has no trailing newline.
    if not dotnet_header([stream.readline().rstrip() for _ in range(3)]):
        raise ValueError("different native SDK or runtime")
    checks = b"compiler readelf C17-epoll address undefined thread Lean leanc CBMC Frama-C".split()
    preflight = [b"PASS " + name for name in checks]
    observed = []
    tail = deque(maxlen=4)
    native = b"48 decisions from src/rattle/bazel-bin/wire agree with Lean"
    trailer = b"Lean rejected treating a complete trailer section as a proper prefix"
    server = b"two-write schedules on the Lean body preserved the following request"
    client = b"accepted Lean trailer fixture at three write widths with exact next response"
    extra = [UPLOAD, REPLY, *SAMPLES, REPLY, AOT, *QUIET] if revision == RC12 else []
    milestones = preflight + [b"rattle", native, *extra, trailer] + [server] * 3 + [client] * 6
    compiler = None
    for line in stream:
        line = line.rstrip(b"\r\n")
        tail.append(line)
        if line.startswith(b"Compatibility run using rustc.") or line.startswith(b"FAIL "):
            raise ValueError("compatibility or failed native check")
        if line.startswith(b"Ubuntu clang version "):
            observed.append(line)
        if line in preflight or line.endswith(b"PASS Frama-C"):
            observed.append(preflight[-1] if line.endswith(b"PASS Frama-C") else line)
        if re.fullmatch(rb"[0-9a-f]{64}  [.][.]/[.]tools/rattle/rattle/build/rattle", line):
            compiler = line
            wire = stream.readline().rstrip()
            if not re.fullmatch(rb"[0-9a-f]{64}  src/rattle/bazel-bin/wire", wire):
                raise ValueError("missing native wire digest")
            observed.append(b"rattle")
        if revision == RC12 and (mark := rc12_mark(line)):
            observed.append(mark)
        if line in (native, trailer):
            observed.append(line)
        if line.endswith(server):
            observed.append(server)
        if line.endswith(client):
            observed.append(client)
    end = [b"'ResponseFieldScan." + name + b"' depends on axioms: [propext, Quot.sound]"
           for name in (b"partition", b"exact", b"interior", b"skippedBlock")]
    if list(tail) != end or observed[1:] != milestones:
        raise ValueError("incomplete native verification record")
    return observed[0], compiler


def strict_result(path, digest, harness, archive, *, revision=run.RC10):
    """Check a collected results.tgz without unpacking logs or executing guest code."""
    if revision not in (run.RC10, RC12):
        raise ValueError("unreviewed strict candidate")
    expected = RC12_DLL if revision == RC12 else GUEST_DLL
    if not re.fullmatch("[0-9a-f]{40}", harness) or path.stat().st_size > watch.MAX_BYTES:
        raise ValueError("invalid controller or result size")
    with path.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != digest:
            raise ValueError("different result archive")
    status = watch.receipt(path, "verify", harness, revision)
    if status:
        raise ValueError(f"guest failed with exit {status}")
    required = {"machine.txt", "guest.log", "c17.log", "verify.log", "exit.txt", "strict.sha256", "Http11.dll"}
    data = {}
    with tarfile.open(path, "r|gz") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if name not in required:
                continue
            if name in data or not member.isfile() or not member.size:
                raise ValueError("duplicate or incomplete guest result")
            if name == "verify.log":
                data[name] = native_results(tar.extractfile(member), revision)
            elif name == "guest.log":
                data[name] = member.size
            elif member.size <= 1 << 20:
                data[name] = tar.extractfile(member).read()
            else:
                raise ValueError("unexpected guest record size")
    if data.keys() != required or data["exit.txt"].strip() != b"0":
        raise ValueError("missing guest records or failed native exit")
    compilers, hashes = c17_results(data["machine.txt"], data["c17.log"], harness, revision)
    if data["verify.log"] != compilers:
        raise ValueError("different native compiler")
    verify(data["Http11.dll"], expected)
    if data["strict.sha256"].splitlines() != [f"{expected}  Http11.dll".encode()]:
        raise ValueError("different guest library receipt")
    with TemporaryDirectory() as tmp:
        strict = Path(tmp) / "Http11.dll"
        strict.write_bytes(data["Http11.dll"])
        guest.compare(archive, strict, revision=revision)
    print("Guest clang and TSan runtime SHA-256", *hashes)
    label = "RC12" if revision == RC12 else "RC10"
    print(f"{label} guest records agree. Review run continuity, logs and teardown separately.")


def inspect(folder, artifact, commit, status, outer, inner):
    bundle = bundle_bytes(folder, artifact, outer, inner)
    with tarfile.open(fileobj=BytesIO(bundle)) as tar:
        def read(name):
            return tar.extractfile("./" + name).read()

        receipt(tar, "rollout", commit, commit, status)
        report = json.loads(read("report.json"))
        traffic = gzip.decompress(read("traffic.json.gz"))
        trace = read("switches.trace").decode()
        if artifact == DIAGNOSTIC[0]:
            if rollup.summarize(report) != json.loads(read("rollup.json")):
                raise ValueError("different page-table summary")
            print("All three page-table summaries matched")

    verify(traffic, report["traffic_sha256"])
    generations = [[], [], []]
    for point in report["samples"]:
        for i, row in enumerate(point["readings"], point["first"]):
            generations[i].append(row)
    keys = ("rss_kib", "hwm_kib", "peak_bytes")
    print(f"Artifact {artifact}, recorded exit {status}")
    for i, rows in enumerate(generations):
        print(f"Generation {i}, {len(rows)} samples, observed maxima",
              {key: max(r[key] for r in rows) for key in keys})
        for j, (a, b) in enumerate(zip(rows, rows[1:]), 1):
            if a["identity"] != b["identity"]:
                raise ValueError("different origins in one generation")
            if b["hwm_kib"] < a["hwm_kib"]:
                print(f"Generation {i}, samples {j} → {j + 1}",
                      {key: (a[key], b[key]) for key in keys}, "events", b["events"],
                      "CPU deltas", {k: b["cpu"][k] - a["cpu"][k] for k in b["cpu"]})

    # Keep the original outcome, including the first exception. A successful
    # reproduction of the failed run is still a failed measurement.
    try:
        replay.check(report, traffic, trace, status, fallback=run.RC9)
    except ValueError as error:
        if status != 1 or str(error) != "lifetime counter decreased":
            raise
        print("REJECTED by the original guard:", error)
    else:
        if status != 0:
            raise ValueError("expected the original rejection")
        print("Rollout replay passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="folder of original Actions ZIPs, or results.tgz for a strict review")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--strict", nargs=3, metavar=("RESULT_SHA256", "REVIEWED_SHA", "WRITER_ZIP"))
    mode.add_argument("--strict-rc12", nargs=3, metavar=("RESULT_SHA256", "REVIEWED_SHA", "LOAD_ZIP"))
    mode.add_argument("--restore", action="store_true", help="also require the RSS diagnostic and failed strict run")
    args = parser.parse_args()
    if args.strict or args.strict_rc12:
        revision = RC12 if args.strict_rc12 else run.RC10
        digest, harness, archive = args.strict or args.strict_rc12
        try:
            strict_result(args.path, digest, harness, Path(archive), revision=revision)
        except (OSError, ValueError, tarfile.TarError):
            parser.error("guest verification failed or evidence is inconsistent")
        return
    folder = args.path
    for artifact, revision, probe in [(18321566346, run.RC9, None), (18345561612, run.RC10, run.PROBE)]:
        target = trial.selected(run.driver.BASE / revision[:8], folder / f"{artifact}.zip",
                                revision, "dotnet", "left", probe_revision=probe)
        print(artifact, target["candidate"]["archive_sha256"], target["app"])
    for case in CASES:
        inspect(folder, *case)
    if args.restore:
        inspect(folder, *DIAGNOSTIC)
        strict_failure(folder)


if __name__ == "__main__":
    main()
