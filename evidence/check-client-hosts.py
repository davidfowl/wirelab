"""Check that tests/library/client_hosts.py rejects a client that breaks a promise of spec/CLIENT-HOSTS.md.

Each change is made in a copy of one library and must fail the named case. Pass library names
to run only those. Rattle is built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import importlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import client_hosts

BUILDS = importlib.import_module("evidence.check-client-pool").BUILDS
SHARP, RATTLE, BLOOD = "src/csharp/ClientHosts.cs", "src/rattle/src/client_hosts.rs", "src/blood/client_hosts.blood"
SHARP_POOL, RATTLE_POOL = "src/csharp/ClientPool.cs", "src/rattle/src/client_pool.rs"
SAME, ALIKE, BAD = "spellings of one origin", "origins that only look alike", "an authority that is not one"
EACH, TOGETHER = "one host cannot take every place", "all hosts share one limit"
ROOM, TURN = "an idle connection makes room, the oldest first", "another host has its turn before a busy one goes on"
FULL, LEAVES, ABSENT = "a wait for the shared limit ends", "a host that is not used goes away", "a host without a server leaves nothing behind"
CLOSES, SLOW, AGAIN = "closing ends the waits and the idle connections", "a host that is slow to connect", "a connection is used again for its host only"
# What is broken, the case that must fail, the file, its text and the altered text.
CHANGES = {
    "csharp": [
        ("keep the case of a name", SAME, SHARP, "return (authority[..colon].ToLowerInvariant(), port);\n", "return (authority[..colon], port);\n"),
        ("keep a port that says 80", ALIKE, SHARP, "port == 80 ? host : ", ""),
        ("forget the port", ALIKE, SHARP, 'port == 80 ? host : $"{host}:{port}"', "host"),
        ("allow port 0", BAD, SHARP, "port is < 1 or > 65535", "port is > 65535"),
        ("no limit for a host", EACH, SHARP, "options.Host, places)", "options.Host with { MaxConnections = 99 }, places)"),
        ("open one too many", TOGETHER, SHARP, "if (taken < most)", "if (taken <= most)"),
        ("never make room", ROOM, SHARP, "oldest?.Evict();", "_ = oldest;"),
        ("make room with the newest", ROOM, SHARP, """long least = long.MaxValue;
            foreach (var pool in entries.Keys)
                if (pool.Oldest is { } since && since < least)""", """long least = long.MinValue;
            foreach (var pool in entries.Keys)
                if (pool.Oldest is { } since && since > least)"""),
        ("do not look if another host waits", TURN, SHARP, "return waiters.Count != 0;", "return taken < 0;"),
        ("wait without a limit", FULL, SHARP_POOL, "TimeSpan.FromMilliseconds(Math.Max(0, left))", "Timeout.InfiniteTimeSpan"),
        ("keep every host", LEAVES, SHARP, "            hosts.Remove(entry.Authority);\n", ""),
        ("lose the shared place of a failed connection", ABSENT, SHARP_POOL, "if (counted) shared?.Give();", "if (counted && !Empty && places > 1) shared?.Give();"),
        ("let requests wait after the close", CLOSES, SHARP, "        places.Close();\n", ""),
    ],
    "blood": [
        ("keep the case of a name", SAME, BLOOD, "if d[i] >= 65 && d[i] <= 90 { d[i] + 32 } else { d[i] }", "d[i]"),
        ("keep a port that says 80", SAME, BLOOD, "if port == 80 { whole } else", "if end == d.len { whole } else"),
        ("forget the port", ALIKE, BLOOD, "if port == 80 { whole } else", "if port != 1 { whole } else"),
        ("allow port 0", BAD, BLOOD, "if value == 0 || value > 65535", "if value > 65535"),
        ("no limit for a host", EACH, BLOOD, "    ClientHosts { gate: HostsGate { options: options.clone(),", "    let more = options.clone()\n    more.each.max_connections = 99\n    ClientHosts { gate: HostsGate { options: more,"),
        ("one lookup at a time", SLOW, BLOOD, "if n.all.view_linear()[i].runs || n.all.view_linear()[i].over { continue }", "if n.all.view_linear()[i].runs { return .None }\n                if n.all.view_linear()[i].over { continue }"),
        ("open one too many", TOGETHER, BLOOD, "if s.open < gate.options.max_connections {", "if s.open <= gate.options.max_connections {"),
        ("let a busy host join the queue with all its requests", TURN, BLOOD, "if s.counts[at].uses >= gate.options.each.max_connections { i += 1; continue }", ""),
        ("take an idle connection of another host", AGAIN, BLOOD, "if s.idle.view_linear()[i].host != host { continue }", ""),
        ("never make room", ROOM, BLOOD, "else if s.idle.len_linear() > 0 {", "else if s.idle.len_linear() > 1000 {"),
        ("make room with the newest", ROOM, BLOOD, "if s.idle.try_remove(0) is .Some(old) { out.push_linear(move old); s.leaving += 1 }", "if s.idle.try_remove(s.idle.len_linear() - 1) is .Some(old) { out.push_linear(move old); s.leaving += 1 }"),
        ("lose the place of a request that gave up", FULL, BLOOD, "                    host_less(mut s, host, 0, 1)\n", ""),
        ("keep every host", LEAVES, BLOOD, "if s.counts[i].open == 0 && s.counts[i].uses == 0 { let _ = s.counts.try_remove(i) }", ""),
        ("do not wake those who wait at the close", CLOSES, BLOOD, "        for i in 0..s.turns.len_linear() { wake(s.turns.view_linear()[i].waiter) }\n", ""),
    ],
    "rust": [
        ("keep the case of a name", SAME, RATTLE, "authority.to_ascii_lowercase()", "authority.to_owned()"),
        ("keep a port that says 80", ALIKE, RATTLE, "if port == 80 { host.clone() } else ", ""),
        ("forget the port", ALIKE, RATTLE, 'format!("{host}:{port}")', "host.clone()"),
        ("allow port 0", BAD, RATTLE, "if port == 0 { None } else { Some((name.to_owned(), port)) }", "Some((name.to_owned(), port))"),
        ("no limit for a host", EACH, RATTLE, "within(&name, self.options,", "within(&name, ClientPoolOptions { max_connections: 99, ..self.options },"),
        ("open one too many", TOGETHER, RATTLE, "if places.taken < self.most", "if places.taken <= self.most"),
        ("never make room", ROOM, RATTLE, "if let Some((_, pool)) = oldest { pool.evict(); }", ""),
        ("make room with the newest", ROOM, RATTLE, "since < *least", "since > *least"),
        ("do not look if another host waits", TURN, RATTLE, "pub(crate) fn wanted(&self) -> bool { ", "pub(crate) fn wanted(&self) -> bool { false && "),
        ("wait without a limit", FULL, RATTLE_POOL, "pool.options.max_wait.saturating_sub(start.elapsed())", "Duration::from_secs(60)"),
        ("keep every host", LEAVES, RATTLE, "entry.users == 0 && entry.pool.empty()", "entry.users > 9"),
        ("lose the shared place of a failed connection", ABSENT, RATTLE_POOL, "if counted && let Some((hub, _)) = &self.hub { hub.give(); }", ""),
        ("let requests wait after the close", CLOSES, RATTLE, "        for turn in &places.waiting { turn.bell.notify_all(); }\n", ""),
    ],
}


def check(name):
    """The number of changes that nobody noticed."""
    missed = 0
    folders, steps, command = BUILDS[name]
    cases = {case[0]: case for case in client_hosts.CASES}
    with tempfile.TemporaryDirectory(prefix="hosts.") as folder:
        copy = Path(folder)
        for part in folders:
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns(".blood"))
        shutil.copy(ROOT / "global.json", copy)
        (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
        run = [part if part == "dotnet" else str(copy / part) for part in command]

        def build():
            for where, step in steps:
                result = subprocess.run(step, cwd=copy / where, capture_output=True, text=True)
                if result.returncode:
                    raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

        build()
        if found := client_hosts.failures(run):
            raise SystemExit(f"{name} fails unaltered: {found}")
        print(name, "unaltered client passed", flush=True)
        for label, case, path, old, new in CHANGES[name]:
            file = copy / path
            text = file.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
            file.write_text(text.replace(old, new))
            build()
            found = client_hosts.failures(run, [cases[case]])
            file.write_text(text)
            missed += not found
            print(f"{name} caught, {label}: {found[0][:150]}" if found else f"{name}: NOBODY NOTICED: {label}", flush=True)
    return missed


def main():
    names = sys.argv[1:] or list(CHANGES)
    # Each one builds in a copy of its own.
    with ThreadPoolExecutor(len(names)) as runs:
        raise SystemExit(sum(runs.map(check, names)) != 0)


if __name__ == "__main__":
    main()
