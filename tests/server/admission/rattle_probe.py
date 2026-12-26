"""Build an observable copy of the native Rattle listener for #103."""
import shutil
from tempfile import TemporaryDirectory
from pathlib import Path

from evidence.rattle_probe import PROJECT, build, prepare, replace

# Use Door's monotonic clock. Ports label accept events. Worker indices are
# reusable, so each accept starts a new identity. Log the first byte after
# resume to keep output off the path from a successful read to clearing idle.
EDITS = [
    ('Ok((socket, peer)) => {', '''Ok((socket, peer)) => {
                eprintln!("{} {index} accept {}", door.now(), peer.port());'''),
    ('if !door.enter(&kick, &|| false) { continue; }',
     '''if !door.enter(&kick, &|| false) { continue; }
                eprintln!("{} {index} enter 0", door.now());'''),
    ('door.leave(index);', '''eprintln!("{} {index} leave 0", door.now());
                door.leave(index);'''),
    ('self.door.since[self.index].store(now, ORDER);',
     '''self.door.since[self.index].store(now, ORDER);
        eprintln!("{now} {} idle 0", self.index);'''),
    ('if !self.reader.buffer().is_empty() { return Ok(true); }',
     '''if !self.reader.buffer().is_empty() {
            eprintln!("{} {} buffered 0", slot.door.now(), slot.index);
            return Ok(true);
        }'''),
    ('slot.resume();', '''let read = slot.door.now();
        slot.resume();
        if matches!(first, Ok(true)) { eprintln!("{read} {} read 0", slot.index); }'''),
    ('kick(index, &|| self.since[index].compare_exchange(since, GIVEN_UP, ORDER, ORDER).is_ok());',
     '''kick(index, &|| {
            let chosen = self.since[index].compare_exchange(since, GIVEN_UP, ORDER, ORDER).is_ok();
            if chosen { eprintln!("{} {index} retire {since}", self.now()); }
            chosen
        });'''),
]
CONTROLS = {
    "early": ("IDLE_MILLIS: u64 = 100;", "IDLE_MILLIS: u64 = 10;"),
    "extra": ("DEFAULT_WORKERS: usize = 8;", "DEFAULT_WORKERS: usize = 9;"),
}


def instrument(work, control=None):
    path = work / "src/phase.rs"
    source = path.read_text()
    for old, new in EDITS:
        source = replace(source, old, new)
    if control:
        source = replace(source, *CONTROLS[control])
    path.write_text(source)


def compile_probe(folder, graph, base, target, control=None):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, base)
        shutil.copytree(PROJECT / "examples", work / "examples")
        instrument(work, control)
        return shutil.copy(build(work, graph, entry=target), folder / (control or target))
