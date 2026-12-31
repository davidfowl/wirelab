"""The small origin profile keeps connection slots separate from worker threads."""

CONNECTIONS = 64
WORKERS = 64


def settings(name):
    return dict(connections=CONNECTIONS, workers=None if name == "C#" else WORKERS)


def arguments(name, port, workers, capacity, connections=None):
    """C# takes a slot limit where the native hosts take a worker count."""
    if connections is None:
        return [str(port), str(workers), str(capacity)]
    if name == "C#":
        return [str(port), str(connections), str(capacity)]
    return [str(port), str(workers), str(capacity), str(connections)]
