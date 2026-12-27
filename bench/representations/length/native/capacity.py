"""Observe temporary length storage and the selected field in finite native exchanges."""
import argparse
import csv
from functools import partial
from io import BytesIO
from pathlib import Path
import subprocess
import sys

from bench.representations.once.selected import edit
from bench.representations.paths.build import build
from tests.library.consumers import HELLO, request, response


def instrument(work, trial, *, peer):
    project = work / "src/rattle"
    source = project / "src/message.rs"
    # Measure storage before framing consumes the normalized length. A scalar
    # has no vector. Both builds still own a slot when the route selects it.
    kind = "Option<usize>" if trial else "Option<Vec<u8>>"
    marker = f"let mut canonical: {kind} = None;"
    edit(source, marker, marker + f'\n    let descriptor = std::mem::size_of::<{kind}>();')
    marker = "    let mut headers = read?;"
    capacity = "0" if trial else "canonical.as_ref().map(|v| v.capacity()).unwrap_or(0)"
    edit(source, marker, marker + """
    let selected_capacity = match &*slot {
        Slot::One(value) => value.capacity(),
        Slot::Empty => 0,
        _ => panic!(),
    };""" + f'\n    eprintln!("{{}} {{}} {{}}", descriptor, {capacity}, selected_capacity);')
    (project / "examples/hello.rs").write_text("""use http11::{Endpoints, Response, ServerOptions};

fn main() -> std::io::Result<()> {
    let endpoints = Endpoints::new()
        .fixed_text("GET", "/", "Hello World!", 0, None)?
        .required("POST", "/text", "Content-Length", 4096, None, |_, field| {
            Response::new(200, field.to_vec())
        })?
        .optional("POST", "/body", "X-Trace", 4096, None, |req, _| {
            Response::new(200, req.into_body())
        })?;
    inspect(&endpoints, ServerOptions::default())
}

""" + peer.read_text())


def cases():
    close = b"Connection: close\r\n"
    yield "get", request(b"GET", b"/", close), HELLO, 0, 0
    chunked = request(b"POST", b"/body", b"Transfer-Encoding: chunked\r\n" + close)
    yield "chunked", chunked + b"3\r\nabc\r\n0\r\n\r\n", b"abc", 0, 0
    for label, raw, body in (("ordinary", b"3", b"abc"), ("padded", b"0" * 1023 + b"3", b"abc"),
                             ("large", b"4096", b"a" * 4096)):
        fields = b"Content-Length: " + raw + b"\r\n" + close
        count = len(str(len(body)))
        yield label, request(b"POST", b"/body", fields) + body, body, count, 0
        yield label + "_text", request(b"POST", b"/text", fields) + body, raw, count, len(raw)


def samples(dest):
    for case, image, body, digits, selected in cases():
        for width in (8192, 64, 1):
            for version in ("before", "after"):
                proc = subprocess.run([dest / version / "native", str(width)], input=image,
                                      capture_output=True, timeout=15, check=True)
                reader = BytesIO(proc.stdout)
                headers = response(reader, 200, body)
                assert headers["Connection"].lower() == "close" and not reader.read()
                descriptor, temporary, field = map(int, proc.stderr.split())
                if descriptor <= 0 or temporary < (digits if version == "before" else 0) or field < selected:
                    raise ValueError((case, width, version, proc.stderr))
                if ((version == "after" or not digits) and temporary) or (not selected and field):
                    raise ValueError("unexpected vector capacity")
                yield case, width, version, descriptor, temporary, field


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dest", type=Path)
    cli.add_argument("--build", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    cli.add_argument("--peer", type=Path, default=Path("bench/representations/native/Peer.rs.inc"))
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    if args.build:
        args.dest.mkdir()
        for root, version in zip(args.build, ("before", "after"), strict=True):
            build(root.resolve(), args.dest / version, version == "after", True,
                  prepare=partial(instrument, peer=args.peer))
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["case", "width", "build", "option_bytes", "digit_capacity", "selected_capacity"])
    out.writerows(samples(args.dest))
