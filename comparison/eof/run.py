"""Compare complete-message decisions and separately count partial streaming data."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from conformance.run import CASES, eof_observation, wire


def stream(h11, method, data, fin):
    client = h11.Connection(h11.CLIENT)
    client.send(h11.Request(method=method, target="/1", headers=[("Host", "localhost")]))
    client.send(h11.EndOfMessage())
    if data:
        client.receive_data(data)
    status = 0
    body = bytearray()
    try:
        while True:
            event = client.next_event()
            if event is h11.NEED_DATA:
                if not fin:
                    raise RuntimeError("h11 unexpectedly needs more input")
                client.receive_data(b"")
                fin = False
            elif isinstance(event, h11.Response):
                status = event.status_code
            elif isinstance(event, h11.Data):
                body.extend(event.data)
            elif isinstance(event, h11.EndOfMessage):
                return status, bytes(body), True
            elif isinstance(event, h11.ConnectionClosed):
                return status, bytes(body), False
            elif not isinstance(event, h11.InformationalResponse):
                raise RuntimeError(event)
    except h11.RemoteProtocolError:
        return status, bytes(body), False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("h11", type=Path, help="path to a trusted h11 checkout")
    args = parser.parse_args()
    checkout = args.h11.resolve()
    sys.path.insert(0, str(checkout))
    import h11
    if Path(h11.__file__).resolve().parent != checkout / "h11":
        raise RuntimeError("expected local h11 checkout")
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    go = subprocess.check_output(["go", "version"], text=True).strip()
    inputs, cuts = [], []
    for case in json.loads(CASES.read_text())["cases"]:
        if not case["id"].startswith("eof."):
            continue
        data = wire(case["head"] + case["encoded"])
        for cut in range(len(data) + 1):
            fin, _, expected = eof_observation(case, cut)
            inputs.append(json.dumps(dict(Method=case["method"], Prefix=base64.b64encode(data[:cut]).decode(), Fin=fin)))
            cuts.append((case, cut, expected, stream(h11, case["method"], data[:cut], fin)))
    if not cuts:
        raise RuntimeError("no EOF vectors")
    answers = subprocess.check_output(["go", "run", HERE / "main.go"], input="\n".join(inputs),
                                      text=True, timeout=120).splitlines()
    counts = {}
    for (case, cut, expected, python), line in zip(cuts, answers, strict=True):
        row = json.loads(line)
        golang = row["Status"], base64.b64decode(row["Data"] or ""), row["Complete"]
        complete = not expected.startswith(b"failed ")
        decoded = wire(case["decoded"])
        wanted = decoded[:max(0, cut - len(case["head"]))] if case["boundary"] == "eof" else decoded
        for name, (status, body, ok) in (("Go", golang), ("h11", python)):
            stats = counts.setdefault(name, {}).setdefault(case["id"], dict(
                cuts=0, complete=0, dataOnFailure=0, fullPayloadOnFailureAt=[]))
            stats["cuts"] += 1
            stats["complete"] += int(ok)
            if not ok and body:
                stats["dataOnFailure"] += 1
                if body == decoded:
                    stats["fullPayloadOnFailureAt"].append(cut)
            if ok != complete or (ok and (status != case["status"] or body != wanted)):
                raise RuntimeError((name, case["id"], cut, status, body, ok, expected))
            if not decoded.startswith(body):
                raise RuntimeError((name, case["id"], cut, "wrong data prefix"))
    print(json.dumps(dict(go=go, h11=revision, vectors=hashlib.sha256(CASES.read_bytes()).hexdigest(),
                          observations=counts), indent=2))


if __name__ == "__main__":
    main()
