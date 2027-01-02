"""Diagnose the original, failed managed rehearsal. Exit 1 for this failed observation."""
import gzip
import json
from pathlib import Path

from bench.rollout.receipts.replay import require
from bench.soak.origin import resources
from evidence.server_build.b9923a21.rollout import replay
from evidence.server_build.d51511ae.rollout import run
from scripts.origin import receipt, rollout

HERE = Path(__file__).resolve().parent / "managed-rc12"
SHA = "0cc6dc3365875db52e636f2a6ec1256f8db4732f"


def diagnose(folder):
    service = folder / "service"
    report = json.loads((service / "report.json").read_bytes())
    require((folder / "receipt").read_text().split() == ["rollout", SHA, SHA, "1"]
            and (service / "capture.txt").read_text().split() == ["1"]
            and (service / "exit.txt").read_text().split() == ["1", "0"]
            and report.get("failure") == "ReportedPeakDecrease", "unexpected guest result")
    try:
        rollout.review(service, rc12=True)
    except resources.ReportedPeakDecrease:
        print("Managed rollout FAILED. The original replay rejected a falling VmHWM.")
    else:
        raise ValueError("did not reproduce the original failure")

    # These questions can still be answered independently. No edited or substituted readings.
    pair = run.targets()
    for port, target in zip(receipt.GENERATIONS, (pair[0], pair[1], pair[0]), strict=True):
        actual = (service / f"{port}.sha256").read_text().splitlines()
        expected = [f"{value}  ./{Path(key).name}" for key, value in target.record["files"].items()]
        require(sorted(actual) == sorted(expected), "different installed files")
    traffic = gzip.decompress((service / "traffic.json.gz").read_bytes())
    replay._check_payload(report, traffic, (service / "switches.trace").read_text(), pair)
    rollout.check_units(report)
    require(not report["issues"] and len(report["windows"]) == 24, "traffic issue")
    for key in ("scheduled", "attempted", "checked"):
        require(sum(w[key] for w in report["windows"]) == 144000, f"different {key}")
    print("Checked 144000 scheduled offers, routing, three service bindings and retirement trace.")

    # Walk the interleaved service snapshots as well as the primary measurements.
    previous = [unit["origin"] for unit in report["units"]]
    drops = []
    for index, point in enumerate(report["samples"]):
        for i, reading in enumerate(point["readings"], point["first"]):
            for row in (reading, reading["service"]["origin"]):
                if resources.hwm_drop(row, previous[i]):
                    drops.append((index, i, previous[i]["hwm_kib"], row["hwm_kib"]))
                previous[i] = row
    require(drops == [(24, 1, 72360, 72304)], "different decrease")
    print("RC12 at zero-based sample 24, VmHWM fell from 72360 to 72304 KiB.")


if __name__ == "__main__":
    diagnose(HERE)
    raise SystemExit(1)
