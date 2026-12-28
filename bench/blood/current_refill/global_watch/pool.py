"""Vary total request workers independently of watches on a shared socket."""
from ..switch_build import change


def pool(src):
    src = change(src, "if args.len() != 2 && args.len() != 3 && args.len() != 5",
                 "if args.len() != 3 && args.len() != 4 && args.len() != 6")
    src = change(src, "if capacity != 512 && capacity != 1024 { return 2 }", """if capacity != 1024 { return 2 }
        let total = std.num.parse_u16(args[1]) ?? 0
        if total != 4 && total != 8 { return 2 }""")
    src = change(src, "for i in 1..args.len()", "for i in 2..args.len()")
    for count in (1, 2, 4):
        original = f", {8//count}, capacity"
        if src.count(original) != count:
            raise ValueError("worker assignment")
        src = src.replace(original, f", total / {count}, capacity")
    return src
