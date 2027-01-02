"""Reproduce the failed queue receipt and locate the lifetime decrease. Always exit nonzero."""
import json
from pathlib import Path

from bench.rollout.receipts.replay import require
from bench.soak.origin import resources
from evidence.server_build.d51511ae.rollout import run
from scripts.origin import queued_switch, receipt

HERE = Path(__file__).resolve().parent / "queue-rc12"
SHA = "0cc6dc3365875db52e636f2a6ec1256f8db4732f"


def diagnose(folder):
    service = folder / "service"
    report = json.loads((service / "queue.json").read_bytes())
    require((folder / "receipt").read_text().split() == ["rollout", SHA, SHA, "1"]
            and (service / "capture.txt").read_text().split() == ["1"]
            and (service / "exit.txt").read_text().split() == ["1", "0"]
            and report.get("failure") == "ValueError", "unexpected guest result")
    old, new = run.targets()
    for port, target in zip(receipt.GENERATIONS, (old, new, old), strict=True):
        actual = (service / f"{port}.sha256").read_text().splitlines()
        expected = [f"{value}  ./{Path(key).name}" for key, value in target.record["files"].items()]
        require(sorted(actual) == sorted(expected), "different installed files")

    # The capture checks queue contents and routing before testing lifetime counters.
    try:
        queued_switch.check(report, rc12=True)
    except ValueError as error:
        require(str(error) == "failed capture", "different replay failure")
    else:
        raise ValueError("unexpected acceptance of a failed capture")
    try:
        receipt.check_lifetimes(report)
    except ValueError as error:
        require(str(error) == "lifetime counter decreased", "different guest failure")
    else:
        raise ValueError("did not reproduce the guest failure")
    point = report["samples"][0]["readings"][0]
    later = point["service"]["origin"]
    require(resources.hwm_drop(later, point) == 8 and point["hwm_kib"] == 40672, "different decrease")
    print("Queue rehearsal FAILED. Initial RC11 VmHWM fell from 40672 to 40664 KiB.")
    queue = report["switches"][-1]["queue"]
    print(f'{len(queue["replies"])} replies in {(queue["answered"] - queue["vacancy"]) / 1e6:.2f} ms from vacancy.')


if __name__ == "__main__":
    diagnose(HERE)
    raise SystemExit(1)
