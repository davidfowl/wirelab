"""Avoid publishing an unchanged NEVER while a prefix moves between seat and worker."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import natural_vacancy as nv
from ..switch_build import change


def skip(src):
    src = change(src, """    let stamp = if guest.closing || guest.upload is .Some(_) || guest.head.len() != 0 { NEVER } else { guest.since }
    publish_slot(table, place, stamp)""", """    // Fresh accepts have empty heads. A returning prefix still
    // carries the unavailable stamp published on dispatch.
    if guest.head.len() == 0 {
        let stamp = if guest.closing || guest.upload is .Some(_) { NEVER } else { guest.since }
        publish_slot(table, place, stamp)
    }""")
    return change(src, "if table.seats[place] is .Some(_) { publish_slot(table, place, NEVER) }",
                  """if table.seats[place] is .Some(guest) && guest.head.len() == 0 {
        publish_slot(table, place, NEVER)
    }""")


def compile_host(binary, example):
    original = nv.recheck
    with patch.object(nv, "recheck", lambda src: skip(original(src))):
        nv.compile_host(binary, example, second=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
