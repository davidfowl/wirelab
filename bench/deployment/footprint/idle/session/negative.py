"""Compile the counterexample in Step.lean and check the two-request boundary."""
from pathlib import Path
import resource
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from ...first_fill.check import PROGRESS, build
from .edit import PIN, edit
from .proof import Body, check, inspector, require

PEER = r'''using Http11;
using Simulation;
using System.Text;

const string get = "GET / HTTP/1.1\r\nHost: a\r\n\r\n";
const string post = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\n";
foreach (var (method, first, second) in new[] { ("GET", get + get, ""), ("POST", post + "hello", post + "world") })
{
    using var stream = new ScriptedStream { WriteAbandoned = () => throw new InvalidOperationException() };
    int calls = 0;
    var task = HttpServer.ServeConnectionAsync(stream, new ServerOptions(), (request, _) =>
    {
        if (request.Method != method || request.Path != "/") throw new InvalidDataException();
        calls++;
        return ValueTask.FromResult(new HttpResponse(200));
    });
    stream.Feed(Encoding.ASCII.GetBytes(first));
    if (second.Length != 0)
    {
        if (calls != 1 || stream.Written.Length == 0) throw new InvalidDataException("first POST");
        if (!task.IsCompleted) stream.Feed(Encoding.ASCII.GetBytes(second));
    }
    stream.End();
    await task.WaitAsync(TimeSpan.FromSeconds(3));
    var heads = Encoding.ASCII.GetString(stream.Written).Split("\r\n\r\n");
    if (heads[^1] != "" || heads[..^1].Any(h => !h.StartsWith("HTTP/1.1 200 ") ||
        !h.Split("\r\n").Contains("Content-Length: 0"))) throw new InvalidDataException();
    Console.WriteLine($"{method} {calls} {heads.Length - 1}");
}
'''


def exercise(root, work):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", PROGRESS, "tests/library/csharp/ScriptedStream.cs"])
    subprocess.run(["tar", "-xC", work], input=archive, check=True)
    edit(work, "step")
    path = work / "src/csharp/Server.cs"
    text = path.read_text()
    require(text.count("return used;") == 1, "unexpected counter return")
    path.write_text(text.replace("return used;", "return used - 1;"))
    project = work / PROGRESS
    (project / "Program.cs").write_text(PEER)
    copyfile(work / "tests/library/csharp/ScriptedStream.cs", project / "ScriptedStream.cs")
    output = work / "out"
    build(project, output)
    mutant = output / "Http11.dll"
    tool = inspector(work)
    loop, step = Body(mutant, inspect=tool), Body(mutant, "ExchangeStep", inspect=tool)
    try:
        check(loop, step)
    except ValueError as error:
        print("Compiled counter control rejected:", error)
    else:
        raise ValueError("counter control escaped")
    for arm, expected in (("pre-debit", "1 1"), ("stock", "2 2"), ("scratch", "2 2")):
        if arm != "pre-debit":
            copyfile(root / arm / "jit/Http11.dll", mutant)
        actual = subprocess.check_output(["dotnet", output / "Progress.dll"], text=True, timeout=10).strip()
        require(actual.splitlines() == ["GET " + expected, "POST " + expected], f"{arm} unexpected calls or responses: {actual}")
        print(arm, "calls and responses", actual)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[1]).resolve(), Path(tmp))
