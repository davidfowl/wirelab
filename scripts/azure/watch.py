"""Collect a bounded archive without extracting guest files on an Actions runner."""
from hashlib import sha256
import os
from pathlib import Path
import re
import tarfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from .lifecycle import group, lease, require, run_id, storage
from .provision import blob_url, RESULT

MAX_BYTES = 256 * 1024 * 1024
WINDOW = 260 * 60


def receipt(path, mode, harness, revision):
    status = None
    with tarfile.open(path, "r|gz") as archive:
        for entry in archive:
            require(archive.offset <= MAX_BYTES * 4, "Archive too large")
            if entry.name == "./receipt":
                require(status is None and entry.isfile() and entry.size <= 128, "Invalid receipt")
                fields = archive.extractfile(entry).read().decode("ascii").split()
                require(fields[:-1] == [mode, harness, revision] and re.fullmatch("[0-9]{1,3}", fields[-1]),
                        "Receipt does not match this run")
                status = int(fields[-1])
    require(status is not None and status <= 255, "Missing or invalid result")
    return status


def collect(path, last):
    owner, expiry = lease(group())
    require(owner == run_id(), "Wrong Azure lease")
    now = int(time.time())
    until = min(now + WINDOW, expiry - 300)
    require(until > now, "Collection deadline passed")
    url = blob_url(storage(owner), RESULT, "r", until + 240)
    while time.time() < until:
        try:
            with urlopen(url, timeout=120) as response:
                size = int(response.headers["Content-Length"])
                require(0 < size <= MAX_BYTES, "Unexpected result size")
                data = response.read(size)
                require(len(data) == size, "Short result")
            path.write_bytes(data)
            print("Result SHA-256", sha256(data).hexdigest())
            return True
        except HTTPError as error:
            if error.code not in (404, 408, 429, 500, 502, 503, 504):
                raise RuntimeError(f"Blob read failed ({error.code})") from None
        except (URLError, TimeoutError):
            pass
        time.sleep(60)
    require(not last and until < expiry - 300, "No result before the collection deadline")
    return False


def outcome(status, mode, rate):
    if mode == "load" and rate == "400":
        require(status == 3, f"Expected a stress observation, got exit {status}")
        return "Stress observation only. No service pass."
    require(status == 0, f"Guest failed with exit {status}. Inspect the result artifact.")
    return f"{mode} completed successfully."


if __name__ == "__main__":
    env = os.environ
    target = Path(env["RUNNER_TEMP"]) / RESULT
    done = collect(target, env["FINAL"] == "true")
    with open(env["GITHUB_OUTPUT"], "a") as file:
        print(f"done={str(done).lower()}", file=file)
    if done:
        mode, sha = env["MODE"], env["GITHUB_SHA"]
        status = receipt(target, mode, sha, env["REVISION"] or sha)
        message = outcome(status, mode, env["RATE"])
        print(message)
        with open(env["GITHUB_STEP_SUMMARY"], "a") as file:
            print(message, file=file)
