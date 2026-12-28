"""One fresh nginx file for the read-only first revision of the board."""
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from ..capture import base, run, require, seed as put


def seed():
    # The same single PUT as TaskBoard. A 201 confirms the file was new.
    put(base.PORT, run.PAYLOAD)


@contextmanager
def host(root):
    require(os.geteuid() != 0, "run nginx as an unprivileged user")
    binary = (root / "nginx").resolve()
    with TemporaryDirectory() as name:
        prefix = Path(name)
        (prefix / "items/tasks").mkdir(parents=True)
        (prefix / "nginx.conf").write_text(f"""daemon off;
worker_processes 2;
pid nginx.pid;
error_log /dev/null;
events {{ worker_connections 4096; }}
http {{
    access_log off;
    sendfile on;
    server {{
        listen 127.0.0.1:{base.PORT};
        root items;
        location = /tasks/1 {{
            dav_methods PUT;
            default_type text/plain;
            etag off;
            add_header ETag '"1"';
        }}
    }}
}}
""")
        cmd = [binary, "-p", prefix, "-c", "nginx.conf", "-e", "/dev/null"]
        # server holds the shared port lock through shutdown. Its TCP
        # readiness connection can succeed before the second worker starts.
        with base.server(cmd, base.PORT) as proc:
            deadline = time.monotonic() + 5
            while len(ids := base.identity(proc.pid)) < 3:
                require(proc.poll() is None and time.monotonic() < deadline, "nginx worker startup")
                time.sleep(.01)
            require(len(ids) == 3 and all(binary.samefile(f"/proc/{p}/exe") for p in ids),
                    "expected one nginx master and two workers")
            run.retained.drained(ids)
            require(base.identity(proc.pid) == ids, "nginx restarted during startup")
            yield proc, ids
