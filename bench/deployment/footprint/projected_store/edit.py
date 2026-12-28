"""Prepare one reusable reply per stored value in a disposable comparison store."""
from pathlib import Path
import sys

from bench.scale.store_projection.build import STORE, change, select


def candidate(original):
    source = select(original, "project")
    source = change(source, "ConcurrentDictionary<string, byte[]>",
                    "ConcurrentDictionary<string, HttpResponse>")
    source = change(source, "var data = request.Body.ToArray();",
                    """// Publish only after construction. Never mutate the reply, lists
        // or owned bytes. Replacement leaves in-flight readers their snapshot.
        var data = new HttpResponse(200, request.Body.ToArray());""")
    return change(source, """return request.SelectedHeaders.Any(field => field is { Name: "if-none-match", Value: "*" })
            ? new HttpResponse(304)
            : new HttpResponse(200, data);""",
                  """foreach (var value in request.Values("if-none-match"))
            if (value == "*") return new HttpResponse(304);
        return data;""")


if __name__ == "__main__":
    path = Path(sys.argv[1]) / STORE / "Program.cs"
    path.write_text(candidate(path.read_text()))
