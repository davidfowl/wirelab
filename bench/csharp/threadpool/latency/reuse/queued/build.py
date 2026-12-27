"""Build the three versions of Http11 and an uninstrumented streaming consumer."""
from pathlib import Path
import sys

from .....idle_buffers.capacity.build import build_client
from ..build import HERE, BACK, build_probe, changes
from ..exits.build import CATCH


def edits(label):
    if label == "stock":
        return []
    if label not in ("success", "both"):
        raise ValueError(label)
    result = changes("reuse")
    if label == "both":
        if BACK.count("        finally") != 1:
            raise ValueError("review the writer guard")
        result.append(("HttpResponseBody.cs", BACK, BACK.replace("        finally", CATCH)))
    return result


def build(work):
    build_client(work)
    # Every GET must cross the producer and SendAsync. Supply the body
    # length up front so the same Go client checks all bytes and connection reuse.
    source = (HERE / "Program.cs.in").read_text()
    create = "var response = new HttpResponse(200, bytes);"
    if source.count(create) != 1:
        raise ValueError("review the app response")
    app = work / "Program.cs.in"
    app.write_text(source.replace(create,
        "var response = HttpResponse.Stream((body, _) => body.WriteAsync(bytes), bytes.Length);"))
    for label in ("stock", "success", "both"):
        build_probe(work / label, [app, HERE / "Boundary.cs.in"], edits(label))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
