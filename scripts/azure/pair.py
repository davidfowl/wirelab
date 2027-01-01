"""Run one separate-driver trial. Keep the SSH byte stream free of diagnostics."""
from contextlib import suppress
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

DRIVER = "wirelab@10.73.0.5"
REPO = "/srv/wirelab/repo"
RESPONDER_EXIT_SECONDS = 10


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


def ssh_command(revision, timing, module, forwarding=()):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected the full harness commit")
    remote = (
        f'cd {REPO} && test "$(git -c safe.directory={REPO} rev-parse HEAD)" = {revision} && '
        '{ uname -r && nproc && python3 --version; } >&2 && '
        f'exec /usr/bin/time -p python3 -B -m bench.soak.origin.split.{module}'
    )
    # Only the SSH client runs on the origin. Time it separately from the remote driver.
    return [
        "/usr/bin/time", "-p", "-o", str(timing),
        "ssh", "-T", "-i", "/root/.ssh/driver", "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
        *forwarding, DRIVER, remote,
    ]


def driver_command(port, revision, results):
    return ssh_command(revision, results / "ssh.time", f"driver {port}",
                       ("-R", f"127.0.0.1:{port}:127.0.0.1:{port}"))


def witnessed(results, revision, args):
    """Only the original pair owns the reverse tunnel and trial protocol."""
    from bench.soak.origin.split import witness

    command = [sys.executable, "-B", "-m", "scripts.azure.pair", str(results), revision, *args]
    try:
        ssh = ssh_command(revision, results / "witness-ssh.time", "witness --respond")
        with (results / "witness.stderr").open("xb") as diagnostics, \
             subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostics,
                              start_new_session=True) as responder:
            try:
                status = witness.capture(results, revision, responder.stdout, responder.stdin, command)
                responder.stdin.close()
                code = responder.wait(timeout=RESPONDER_EXIT_SECONDS)
                digest = sha256((results / "witness.jsonl").read_bytes()).hexdigest()
                with (results / "witness-exit.json").open("x") as stream:
                    print(json.dumps(dict(sha256=digest, responder_exit=code)), file=stream)
                if code:
                    raise ValueError(f"witness SSH exited with status {code}")
                return status
            finally:
                # /usr/bin/time is the group leader. Killing just that process
                # could leave its SSH child waiting on the remote responder.
                if responder.returncode != 0:
                    with suppress(BrokenPipeError):
                        responder.stdin.close()
                    with suppress(ProcessLookupError):
                        os.killpg(responder.pid, signal.SIGKILL)
                    responder.wait()
    except (ValueError, OSError, EOFError, subprocess.SubprocessError) as error:
        print(f"Clock witness incomplete: {error}", file=sys.stderr)
        return 2


def pair_status(host_exit, driver_exit):
    if driver_exit != 0 or host_exit not in (0, 1, 2, 3):
        return 2
    return host_exit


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
    return pair_status(report["host_exit"], report.get("driver_exit"))


def main(args):
    if args[0] == "--witness":
        return witnessed(Path(args[1]), args[2], args[3:])
    return run(Path(args[0]), args[1], args[2:])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--witness"]:
        # Unwind both process groups if the outer load deadline expires.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(2))
    raise SystemExit(main(sys.argv[1:]))
