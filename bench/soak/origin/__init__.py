"""The small origin profile keeps connection slots separate from worker threads."""

CONNECTIONS = 64
WORKERS = 64


def settings(name):
    return dict(connections=CONNECTIONS, workers=None if name == "C#" else WORKERS)
