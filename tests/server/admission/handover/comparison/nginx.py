"""Run the pinned nginx in one loopback process for the admission comparison."""
from pathlib import Path


def command(binary: Path, work: Path, port: int, limit: int) -> list[str]:
    if not 0 < port < 65536 or limit < 0:
        raise ValueError("expected a TCP port and a nonnegative client limit")
    # nginx 52f869bc, src/event/ngx_event.c:796-809 and ngx_event_accept.c:142.
    # The sole listening socket consumes one record. With master_process off
    # there is no worker channel. Omit the directive for the default control.
    connections = f"worker_connections {limit + 1};" if limit else ""
    prefix = work.resolve()
    (prefix / "logs").mkdir(exist_ok=True)
    config = prefix / "nginx.conf"
    config.write_text(f"""daemon off;
master_process off;
error_log stderr warn;
events {{ {connections} }}
http {{
    access_log off;
    server {{
        listen 127.0.0.1:{port};
        location = / {{ return 200 "Hello World!"; }}
    }}
}}
""")
    return [str(binary.resolve()), "-p", str(prefix) + "/", "-c", str(config)]
