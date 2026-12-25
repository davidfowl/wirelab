"""Replay the kit on production servers and explain the first difference on each schedule.

The kit's own runner stops at the first mismatch. That suits a server you are
fixing. Here the next schedule still runs. A mismatch is one of two kinds:

  details   Same decision: the same statuses, content and close. Some field,
            length or error page differs from what the profile asks for.
  decision  The server accepted, refused, answered or closed differently.

Each difference must match exactly one entry in differences.json. Anything
without an entry, and any entry that matches nothing, fails the run.
"""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "conformance"))
import request_body  # noqa: E402
import run  # noqa: E402
import shutdown  # noqa: E402

PROFILES = ("server", "storage", "stream", "pressure", "shutdown", "requestBody")
WIRE = ("server", "storage", "stream")
KINDS = ("allowed", "stricter", "finding")
QUIET = 1.0  # A server that sends nothing for this long kept the connection open.
FIRST = 4.0


def capture(address, writes, end_input):
    """Send one schedule and collect everything the server sends."""
    data, ending = bytearray(), "open"
    with socket.create_connection(address, run.TIMEOUT) as peer:
        try:
            for part in writes:
                peer.sendall(part)
            if end_input:
                peer.shutdown(socket.SHUT_WR)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The server may answer and close first. Read what it sent.
        try:
            while True:
                peer.settimeout(QUIET if data else FIRST)
                part = peer.recv(65536)
                if not part:
                    ending = "closed"
                    break
                data += part
        except TimeoutError:
            pass
        except ConnectionResetError:
            ending = "reset"
    return bytes(data), ending


def bodyless(case, end_input):
    """Which replies answer a HEAD, in request order."""
    if case["id"] == "server.request-line":
        return [False, True]
    follow = [] if end_input else [case["next"].startswith("HEAD ")]
    return [case["head"].startswith("HEAD "), *follow]


def parse(data, heads):
    """Split captured bytes into (status, body, note) for the comparison profiles."""
    replies, position = [], 0
    while position < len(data):
        end = data.find(b"\r\n\r\n", position)
        start = re.match(rb"HTTP/1\.[01] (\d{3})", data[position:position + 12])
        if not start or end < 0:
            replies.append((None, data[position:], "not a reply head"))
            break
        fields = {}
        for raw in data[position:end].split(b"\r\n")[1:]:
            name, _, value = raw.partition(b":")
            fields.setdefault(name.lower(), []).append(value.strip())
        status, position = int(start[1]), end + 4
        head = len(replies) < len(heads) and heads[len(replies)] and status < 400
        if head or status in (204, 304) or status < 200:
            replies.append((status, b"", ""))
        elif fields.get(b"transfer-encoding", [b""])[-1].lower() == b"chunked":
            body, position, done = chunks(data, position)
            replies.append((status, body, "" if done else "incomplete"))
        elif b"content-length" in fields:
            length = fields[b"content-length"][0]
            try:
                size = int(length) if length.isdigit() else None
            except ValueError:
                size = None
            if size is None:
                replies.append((status, data[position:], "incomplete"))
                break
            body = data[position:position + size]
            position += len(body)
            replies.append((status, body, "" if len(body) == size else "incomplete"))
        else:
            replies.append((status, data[position:], "until close"))
            position = len(data)
    return replies


def chunks(data, position):
    body = bytearray()
    while True:
        end = data.find(b"\r\n", position)
        try:
            size = int(data[position:end].partition(b";")[0], 16) if end >= 0 else None
        except ValueError:
            size = None
        if size is None or size < 0:
            return bytes(body), len(data), False
        position = end + 2
        if not size:
            while (end := data.find(b"\r\n", position)) > position:
                position = end + 2
            return bytes(body), end + 2 if end >= 0 else len(data), end >= 0
        body += data[position:position + size]
        position += size
        if data[position:position + 2] != b"\r\n":
            return bytes(body), len(data), False
        position += 2


def wanted(expected, heads):
    """The profile's replies in the same form as parse()."""
    image = bytearray()
    for message, data in expected:
        image += b"HTTP/1.1 %d x\r\n" % message["status"]
        if "length" in message:
            image += b"Content-Length: %d\r\n" % message["length"]
        if "coding" in message:
            image += b"Transfer-Encoding: chunked\r\n"
        image += b"\r\n" + (run.wire(message["data"]) if data is None else data)
    return parse(bytes(image), heads)


def outline(replies, ending):
    parts = []
    for status, body, note in replies:
        if status is None:
            parts.append(f"{len(body)} bytes with no status line")
        else:
            parts.append(f"{status}{' ' + note if note and note != 'until close' else ''}")
    return ", ".join(parts or ["no reply"]) + ", " + ending


def judge(case, writes, end_input, expected, address):
    data, ending = capture(address, writes, end_input)
    heads = bodyless(case, end_input)
    try:
        reader = io.BytesIO(data)
        for message, body in expected:
            run.reply(reader, message, body)
        run.equal(reader.read(1), b"", "EOF")
        run.equal(ending, "closed", "connection")
        return dict(verdict="same")
    except ValueError as error:
        detail = str(error)
    seen, want = parse(data, heads), wanted(expected, heads)

    def decision(replies):
        # The text of an error page is not a decision.
        return [(status, None if status and status >= 400 else body, note == "incomplete")
                for status, body, note in replies]

    # A server that closes with unread input can reset the connection. Whether
    # it does is a race, so it is counted on its own and never decides alone.
    same = decision(seen) == decision(want) and ending != "open"
    row = dict(verdict="details" if same else "decision", expected=outline(want, "closed"),
               observed=outline(seen, "closed" if ending == "reset" else ending), detail=detail[:300])
    return dict(row, reset=True) if ending == "reset" else row


def wire_rows(profile, cases, command):
    make = run.storage_exchanges if profile == "storage" else run.server_exchanges
    with run.endpoint(command, 0) as address:
        for case in cases:
            for label, writes, end_input, expected in make(case):
                yield dict(schedule=f"{case['id']}: {label}", **judge(case, writes, end_input, expected, address))


def scripted_row(schedule, error):
    if error is None:
        return dict(schedule=schedule, verdict="same")
    return dict(schedule=schedule, verdict="decision", expected="as the profile", observed=error[:300])


def pressure_results(cases, command):
    for case in cases:
        with run.endpoint(command, 0) as address:
            schedules = run.pressure(case, address)
            for name in ("resume", "disconnect"):
                try:
                    next(schedules)
                    yield f"{case['id']}: {name}", None
                except (ValueError, OSError) as error:
                    yield f"{case['id']}: {name}", str(error)
                    return


def shutdown_results(cases, command):
    for case in cases:
        # The project schedule always decides the verdict. If a waiting peer
        # fails its EOF check, use a fresh process with a different order:
        # release on draining, then collect the two waiting peers' outcomes.
        [strict] = shutdown.observe_cases([case], command, 0)
        row = scripted_row(case["id"], strict.get("error"))
        if strict.get("waitingPeerError"):
            [probe] = shutdown.observe_cases([case], command, 0, collect_peers=True)
            row["followUp"] = {k: probe[k] for k in ("peers", "activeError", "controlError") if k in probe}
            if "peers" not in probe:
                row["followUp"]["setupError"] = probe.get("error", "missing peer observations")
        yield row


def request_body_label(case):
    return (f"requestBody: {case.action} {'chunked' if case.chunked else 'fixed'}{' expect' if case.expect else ''}"
            f"{' close' if case.closing else ''}{'' if case.cut is None else f' EOF after {case.cut}'}")


def request_body_results(command):
    for case in request_body.schedules():
        name = request_body_label(case)
        try:
            request_body.observe(command, case)
            yield name, None
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            yield name, str(error)


def replay(server, command):
    vectors = json.loads(run.CASES.read_text())["cases"]
    for profile in PROFILES:
        if profile not in server["profiles"]:
            continue
        argv = [part.format(**command) for part in server["profiles"][profile]]
        cases = [c for c in vectors if c["id"].startswith(profile + ".")]
        if profile in WIRE:
            rows = wire_rows(profile, cases, argv)
        elif profile == "shutdown":
            rows = shutdown_results(cases, argv)
        else:
            results = request_body_results(argv) if profile == "requestBody" else pressure_results(cases, argv)
            rows = (scripted_row(label, error) for label, error in results)
        for row in rows:
            yield dict(profile=profile, **row)


def expected_schedules(server):
    """Enumerate independently of the network run, including work after a failed schedule."""
    vectors = json.loads(run.CASES.read_text())["cases"]
    for profile in server["profiles"]:
        if profile == "requestBody":
            for case in request_body.schedules():
                yield profile, request_body_label(case)
            continue
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile}")
        for case in vectors:
            if not case["id"].startswith(profile + "."):
                continue
            if profile == "shutdown":
                yield profile, case["id"]
            elif profile == "pressure":
                for name in ("resume", "disconnect"):
                    yield profile, f"{case['id']}: {name}"
            else:
                make = run.storage_exchanges if profile == "storage" else run.server_exchanges
                for label, *_ in make(case):
                    yield profile, f"{case['id']}: {label}"


def coverage(name, server, rows):
    expected = set(expected_schedules(server))
    actual = Counter((row["profile"], row["schedule"]) for row in rows)
    return [f"{name}: {key} expected {int(key in expected)} row, got {actual[key]}"
            for key in sorted(expected | actual.keys()) if actual[key] != int(key in expected)]


def matches_follow_up(entry, row):
    # A known reset cannot excuse a new failure on the active connection.
    # Bind the entire second observation, including any host-control failure.
    expected = entry.get("followUp")
    if expected and "activeError" in expected:
        phase = row["schedule"].split(".")[1]
        expected = dict(expected, activeError=expected["activeError"].replace("{phase}", phase))
    return expected == row.get("followUp")


def explain(name, rows, entries):
    """Attach one entry to each difference. Return the problems."""
    problems, used = [], Counter()
    for row in rows:
        if row["verdict"] == "same":
            continue
        found = [e for e in entries if name in e["servers"] and e["verdict"] == row["verdict"]
                 and e["profile"] == row["profile"]
                 and re.fullmatch(e["schedule"], row["schedule"])
                 and ("detail" not in e or e["detail"] == row.get("detail"))
                 and matches_follow_up(e, row)
                 and re.search(e["observed"], row["observed"] if row["verdict"] == "decision" else row["detail"])]
        if len(found) != 1:
            problems.append(f"{name}: {len(found)} explanations for {row}")
            continue
        row["difference"] = found[0]["id"]
        used[found[0]["id"]] += 1
    ran = {row["profile"] for row in rows}
    for entry in entries:
        if name in entry["servers"] and entry["profile"] in ran and not used[entry["id"]]:
            problems.append(f"{name}: {entry['id']} matched nothing. Has the server changed?")
    return problems


def load_entries(path):
    entries = json.loads(path.read_text())
    if len({e["id"] for e in entries}) != len(entries):
        raise ValueError("repeated difference id")
    for entry in entries:
        if entry["kind"] not in KINDS or not entry["why"]:
            raise ValueError(f"{entry['id']} needs a kind from {KINDS} and a reason")
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("servers", nargs="*", help="names from servers.json, by default all whose tools are given")
    parser.add_argument("--nginx", type=Path, help="nginx binary, see comparison/boundary/build-nginx.sh")
    parser.add_argument("--kestrel", action="store_true", help="build and run the Kestrel adapter, needs the .NET SDK")
    parser.add_argument("--manifest", type=Path, default=HERE / "servers.json")
    parser.add_argument("--differences", type=Path, default=HERE / "differences.json")
    parser.add_argument("--results", type=Path, help="write one JSON file per server to this directory")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    entries = load_entries(args.differences)
    missing = set(args.servers) - manifest.keys()
    if missing:
        parser.error(f"unknown servers {sorted(missing)}")
    available = {"nginx": bool(args.nginx), "kestrel": args.kestrel}
    names = args.servers or [n for n, s in manifest.items() if available.get(s.get("needs"), True)]
    problems = []
    with tempfile.TemporaryDirectory() as work:
        for name in names:
            server = manifest[name]
            if not available.get(server.get("needs"), True):
                parser.error(f"{name} needs --{server['needs']}")
            command = dict(here=str(HERE), root=str(ROOT), work=f"{work}/{name}",
                           nginx=str(args.nginx.resolve()) if args.nginx else "")
            Path(command["work"]).mkdir()
            for step in server.get("build", []):
                subprocess.run([part.format(**command) for part in step], check=True, stdout=sys.stderr, cwd=ROOT)
            version = subprocess.run([part.format(**command) for part in server["version"]], check=True,
                                     capture_output=True, text=True)
            version = (version.stdout or version.stderr).strip()
            started = time.monotonic()
            rows = list(replay(server, command))
            problems += coverage(name, server, rows)
            problems += explain(name, rows, entries)
            print(f"{name} · {version} · {time.monotonic() - started:.0f} s")
            for profile in PROFILES:
                counts = Counter(r["verdict"] for r in rows if r["profile"] == profile)
                if counts:
                    print(f"  {profile:12} {counts.total():4} schedules  {counts['same']:4} same  "
                          f"{counts['details']:4} details  {counts['decision']:4} decision")
                else:
                    print(f"  {profile:12} not run. {server['notRun'].get(profile, 'No reason recorded.')}")
            if resets := sum(r.get("reset", False) for r in rows):
                print(f"  {resets} replies ended in a reset. This varies between runs.")
            for entry in entries:
                count = sum(r.get("difference") == entry["id"] for r in rows)
                if count:
                    print(f"  {entry['kind']:8} {entry['id']} ({count})")
            if args.results:
                args.results.mkdir(parents=True, exist_ok=True)
                path = args.results / f"{name.lower()}.json"
                path.write_text(json.dumps(dict(server=name, version=version, rows=rows), indent=1) + "\n")
    for problem in problems:
        print(problem, file=sys.stderr)
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
