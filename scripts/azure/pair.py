"""Run one separate-driver trial. Keep the SSH byte stream free of diagnostics."""
import json
from pathlib import Path
import re
import subprocess
import sys

DRIVER = "wirelab@10.73.0.5"
REPO = "/srv/wirelab/repo"


def endpoint(stderr, log):
    for line in stderr:
        log.write(line)
        try:
            record = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(record, dict) and "nginx_loopback_port" in record:
            port = record["nginx_loopback_port"]
            if type(port) is not int or not 1024 <= port <= 65535:
                raise ValueError("invalid nginx port")
            return port
    raise ValueError("host exited before publishing the nginx port")


def driver_command(port, revision, results):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected the full harness commit")
    remote = (
        f'cd {REPO} && test "$(git -c safe.directory={REPO} rev-parse HEAD)" = {revision} && '
        '{ uname -r && nproc && python3 --version; } >&2 && '
        f'exec /usr/bin/time -p python3 -B -m bench.soak.origin.split.driver {port}'
    )
    # Only the SSH client runs on the origin. Time it separately from the remote driver.
    return [
        "/usr/bin/time", "-p", "-o", str(results / "ssh.time"),
        "ssh", "-T", "-i", "/root/.ssh/driver", "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
        "-R", f"127.0.0.1:{port}:127.0.0.1:{port}", DRIVER, remote,
    ]


def run(results, revision, args):
    command = ["prlimit", "--nofile=512:512", sys.executable, "-B", "-m",
               "bench.soak.origin.split.host", *args]
    report = dict(harness=revision, driver=DRIVER)
    with (results / "host.stderr").open("xb", buffering=0) as log, \
         (results / "driver.stderr").open("xb") as diagnostics:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as host:
            try:
                port = endpoint(host.stderr, log)
                report["loopback_port"] = port
                with subprocess.Popen(driver_command(port, revision, results), stdin=host.stdout,
                                      stdout=host.stdin, stderr=diagnostics) as driver:
                    # A dead peer must cause EOF. Don't keep extra pipe ends in this process.
                    host.stdin.close()
                    host.stdout.close()
                    for line in host.stderr:
                        log.write(line)
                    report["driver_exit"] = driver.wait()
                    report["host_exit"] = host.wait()
            except (ValueError, OSError) as error:
                report["error"] = str(error)
                host.kill()
                report["host_exit"] = host.wait()
            finally:
                (results / "transport.json").write_text(json.dumps(report, indent=2) + "\n")
    if report.get("driver_exit") != 0 or report["host_exit"] not in (0, 1, 2, 3):
        return 2
    return report["host_exit"]


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]), sys.argv[2], sys.argv[3:]))
