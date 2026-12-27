"""Build separate finite consumers with size observations, never for timing."""
import argparse
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.representations.once.selected import edit
from . import build

HERE = Path(__file__).resolve().parent
BUILDS = ("baseline", *build.CHANGES)


def instrument(work, trial, *, study):
    # Use one common route table including a single fixed reply. The timing
    # consumer for fragments adds further routes, which we don't need here.
    build.configure(work, trial, study=study)
    root = work / "src/rattle"
    consumer = root / "examples/hello.rs"
    template = (build.STUDIES / "specialize/routes.rs").read_text()
    template = template.replace("Response, Server, ServerOptions", "Response, ServerOptions")
    template = template.replace("    let port = std::env::args().nth(1).unwrap();\n", "")
    start = template.index("    let server = Server::bind(")
    consumer.write_text(template[:start] + "    inspect(&endpoints, options)\n}\n\n" +
                        (HERE / "Peer.rs.inc").read_text())

    source = root / "src/message.rs"
    if study == "storage":
        marker = "        if done { return Some(result); }"
        edit(source, marker, '''        eprintln!("line {} {}", scratch.len(), scratch.capacity());
''' + marker)
        marker = "            return Some(());\n        }\n        if count >= MAX_FIELDS"
        edit(source, marker, '''            eprintln!("name {} {}", short.len(), long.capacity());
''' + marker)
    else:
        marker = "        if raw.len() + 2 > budget {"
        edit(source, marker, '''        eprintln!("line {} {}", raw.len(), raw.capacity());
''' + marker)

    marker = "    let mut headers = read?;"
    edit(source, marker, marker + '''
    match &*slot {
        Slot::One(value) => eprintln!("slot {} {}", value.len(), value.capacity()),
        Slot::Many(values) => {
            for value in values {
                eprintln!("slot {} {}", value.len(), value.capacity());
            }
        }
        Slot::Empty => {}
        Slot::Excess => panic!(),
    }''')
    marker = "        self.remaining -= count;"
    edit(source, marker, '''        eprintln!("chunk {} {}", count, self.raw.capacity());
''' + marker)
    if study == "lifetime":
        marker = "        std::mem::take(&mut self.raw)"
        edit(source, marker, '''        eprintln!("move {} {}", self.raw.len(), self.raw.capacity());
''' + marker)

    endpoint = root / "src/endpoints.rs"
    marker = "    fn new(request: &'a mut Request) -> Self {"
    edit(endpoint, marker, marker + '''
        eprintln!("body {} {}", request.body.len(), request.body.capacity());
        for (_, value) in &request.trailers {
            eprintln!("trailer {} {}", value.len(), value.capacity());
        }''')
    if study == "fragments":
        marker = "        let fixed = Box::new(super::FixedText::new(text)?);"
        edit(endpoint, marker, marker + '''
        eprintln!("descriptor {} {}", text.len(), std::mem::size_of::<super::FixedText>());''')


def compile_all(dest, compat):
    engine = "rust" if compat else "native"
    if dest.is_symlink() or dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)
        for study in BUILDS:
            prepare = partial(instrument, study=study)
            trial = study != "baseline"
            directory = stage / study
            directory.mkdir()
            if compat:
                build.compatibility(directory, trial, prepare)
            else:
                build.paths.build(build.ROOT, directory, trial, True, prepare=prepare)
            if not (directory / engine).is_file():
                raise FileNotFoundError(directory / engine)
        stage.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--compat", action="store_true")
    args = parser.parse_args()
    compile_all(args.dest.absolute(), args.compat)
