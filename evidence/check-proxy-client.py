"""Check that tests/library/proxy.py rejects a proxy that breaks a rule of spec/PROXY.md.

Each change is made in a copy of one library and must fail the named case."""
from pathlib import Path
import importlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import proxy

BUILDS = importlib.import_module("evidence.check-client-pool").BUILDS
PROXY, REPLY = "src/csharp/Proxy.cs", "src/csharp/ClientReply.cs"
# What is broken, the case that must fail, the file, its text and the altered text.
CHANGES = {
    "csharp": [
        ("keep what Connection names", "fields that Connection names go", PROXY, " || named.Contains(name)) continue;\n            if (name == \"max", ") continue;\n            if (name == \"max"),
        ("keep a known field for one connection", "fields for one connection go", PROXY, '"keep-alive", "te", "trailer"', '"te", "trailer"'),
        ("pass our login on", "fields for one connection go", PROXY, ', "proxy-authorization"\n', "\n"),
        ("believe a client's address", "a client cannot fake our fields", PROXY, 'name.StartsWith("x-forwarded-", StringComparison.Ordinal) || named', "named"),
        ("believe a field of our own", "a client cannot fake our fields", PROXY, "removed = [.. Hop, .. Written, .. own];", "removed = [.. Hop, .. Written];"),
        ("overlook an underscore", "a client cannot fake our fields with an underscore", PROXY, "name.Replace('_', '-').ToLowerInvariant()", "name.ToLowerInvariant()"),
        ("remove what the client named at the end", "a client cannot name our fields away", PROXY, "        outgoing.Headers.AddRange(kept);", "        outgoing.Headers.AddRange(kept.Where(field => !named.Contains(Fold(field.Name))));"),
        ("replace Via", "Via grows", PROXY, "via == null ? $\"1.1 {options.Name}\" : $\"{via}, 1.1 {options.Name}\"", "$\"1.1 {options.Name}\""),
        ("do not notice a loop", "a loop is refused", PROXY, "if (Mentions(field.Value, options.Name)) return new(508);", ""),
        ("let Connection hide a loop", "a loop that Connection hides is refused", PROXY, "if (Mentions(field.Value, options.Name))", "if (!named.Contains(name) && Mentions(field.Value, options.Name))"),
        ("leave Max-Forwards alone", "Max-Forwards of OPTIONS goes down by one", PROXY, "Math.Min(more - 1, options.MaxForwards)", "Math.Min(more, options.MaxForwards)"),
        ("forward at zero", "Max-Forwards of OPTIONS ends here", PROXY, "if (hops == 0)", "if (hops < 0)"),
        ("forward TRACE", "TRACE is refused", PROXY, 'request.Method is "CONNECT" or "TRACE"', 'request.Method is "CONNECT"'),
        ("allow a parent segment", "an encoded parent segment", PROXY, 'segment.Replace("%2e", ".", StringComparison.OrdinalIgnoreCase)', "segment"),
        ("decode the target", "bytes of a target stay as they are", PROXY, "if (target[0] is '/' or '*') return target;", "if (target[0] is '/' or '*') return Uri.UnescapeDataString(target);"),
        ("send an absolute target on", "an absolute target", PROXY, "if (target[0] is '/' or '*') return target;", "if (target.Length > 0) return target;"),
        ("ask for / instead of *", "OPTIONS for the whole server", PROXY, 'request.Method == "OPTIONS" ? "*" : "/"', '"/"'),
        ("keep hop fields of a reply", "fields of a reply", PROXY, 'if (Hop.Contains(name) || name is "content-length"', 'if (name is "content-length"'),
        ("keep what a reply's Connection names", "fields of a reply", PROXY, 'or "date" || named.Contains(name)) continue;', 'or "date") continue;'),
        ("call a value we cannot write a success", "a value that we cannot write", PROXY, "|| field.Value.Any(static c => c is not ('\\t' or (>= ' ' and <= '~')))) return null;", ") return null;"),
        ("forget the length of a reply to HEAD", "a reply to HEAD", PROXY, "head ? Stated(reply.Headers) : reply.ContentLength", "reply.ContentLength"),
        ("do not say that content is expected", "the origin allows the content", PROXY, "ExpectContinue = expect && source != null", "ExpectContinue = expect && source == null"),
        ("grant the content at once", "the origin allows the content", "src/csharp/ServerApplication.cs", "head.Continue && !late", "head.Continue && (late || !late)"),
        ("never grant the content", "the origin allows the content", "src/csharp/HttpRequestBody.cs", "if (!Grant) return default;", "if (Grant || !Grant) return default;"),
        ("wait for content that nobody wants", "a refusal does not wait for the content", PROXY, "            await body.WaitAsync(cancellation);\n", ""),
        ("take a timeout for a bad reply", "an origin that never answers", PROXY, "ClientFailureReason.TimedOut => 504,\n", ""),
        ("take a full pool for a bad reply", "no place in the pool", PROXY, "ClientFailureReason.PoolFull or ClientFailureReason.PoolClosed => 503,\n", ""),
        ("close after a reply without content", "a reply to HEAD", REPLY, "&& content) stop.Cancel();", ") stop.Cancel();"),
        ("end a short reply well", "a reply cut short never looks whole", PROXY, "await using (reply) await reply.CopyToAsync(new Sink(body));", "await using (reply) try { await reply.CopyToAsync(new Sink(body)); } catch (Exception) { }"),
        ("keep a reply that nobody reads", "a client that leaves gives its connection up", REPLY, "await destination.WriteAsync(bytes, cancellation);", "try { await destination.WriteAsync(bytes, cancellation); } catch (Exception) { }"),
    ],
}


def main():
    missed = 0
    for name in sys.argv[1:] or CHANGES:
        folders, steps, command = BUILDS[name]
        cases = {case: (case, *rest) for case, *rest in proxy.CASES}
        with tempfile.TemporaryDirectory(prefix="proxy.") as folder:
            copy = Path(folder)
            for part in folders:
                shutil.copytree(ROOT / part, copy / part)
            shutil.copy(ROOT / "global.json", copy)
            run = [part if part in ("dotnet", "--async") else str(copy / part) for part in command]

            def build():
                for where, step in steps:
                    result = subprocess.run(step, cwd=copy / where, capture_output=True, text=True)
                    if result.returncode:
                        raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

            build()
            if found := proxy.failures(run):
                raise SystemExit(f"{name} fails unaltered: {found}")
            print(name, "unaltered proxy passed", flush=True)
            for label, case, path, old, new in CHANGES[name]:
                file = copy / path
                text = file.read_text()
                if text.count(old) != 1:
                    raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
                file.write_text(text.replace(old, new))
                build()
                found = proxy.failures(run, [cases[case]])
                file.write_text(text)
                missed += not found
                print(f"{name} caught, {label}: {found[0][:150]}" if found else f"{name}: NOBODY NOTICED: {label}", flush=True)

    raise SystemExit(missed != 0)


if __name__ == "__main__":
    main()
