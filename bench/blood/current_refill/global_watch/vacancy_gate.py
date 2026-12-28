"""Use the existing public admission and split deadline checks unchanged."""
from argparse import ArgumentParser
from pathlib import Path

from . import public
from .. import dispatch

PIN = "5785927a702ce29dd2d186d66cbe0a30d79daf7e372123be9667aed30777360f"
RECHECK = "764d545f9ee6bf5731cbb5e61901850356c55062fc05b6c655339af7d97d31a0"
MIRROR = "4c1cef7f62670e69469965dbc1a05d0474ab86c39b6339e61019d85dae574879"
DRAIN = "849938429b37069c016a53bfd91249369498f43052ba67773d82f66e17bc5372"
PARK = "d07496702a637974770f5a9d75ee56008dafb94df9bdcbc05840620a1161f9b6"
OCCUPANCY = "e67b13b1c6f4a491329c2af3cb0bbac9ce9aa66826f6de5e0bbd97a9bae6292a"
REPLY = "e6d6b0952168ccf5ca88473efa1964754e05cbc0cc3421b128d1f0aab18b8ef6"
ARMED = "03e09f27225bc145336e50403a428f1493d61f7a4b2f382fc81b98ecce81fe43"
HEAD = "935a9d15a43a36344ace2b5c1a5c919339114419832fcba8b256cbe8e70bed03"
PARENT = "877ac6fb1b48d381d1feeba6b3cdabc7f25786b66894a0332bcd0e245a1f66e3"
RECEIVE = "3a8d9fffb9de8e9cfb8b81d157cf6403ff0906009d2345057dfc15c1f473190d"
PENDING_LOOK = "eae4feecbadefcd50a99ea7eb1698d81931b06b74977128a5e6706f55367b65f"
VACANT_PROBE = "a1de3ffb2789ee5bfea7347393bc51bb955c4a95521d6ab3a418f65135e53fe9"
RELEASE_MOVE = "ce1fee746526327cbd74325604b2926f01e446cb7e7eea783d3cc359720a0574"
MOVE_ALIGNED = "79ad0a76169eaed0de13615ff0f7544243b3fc765135ad19febfba9d52edad0e"
ARMED_MOVE = "93848dced3d88127cf1ca67899ff7b7656de2c2fce981f7da2d83e485dcef7dd"
CURRENT_MAIN = "24e0a8736c0f29768a924f85da9c6723ff0bd3c05e7a44cf935faac8860a8cbb"
FIXED_MAIN = "451ea2701035f88a17987c629600dd235ce2eecc059d9ca8fa6c8f3b1b94d480"
IDLE_GUARD = "42e0b4f927d4ac09d93293176d6db00b9773da59ddaa2082118596a7a79ca350"
ARMED_PRESSURE = "94273d61dc8805e9a8126a112efb239848d8e3e923d0a7dc7d320e7ed8523d33"
ONE_BUFFER = "51c9a37ec412aa3e32b450d287d2c7e450c087f472e65f578f2815855a27c061"
WORKER_BUFFERS = "abc99ef418af05acba004d802b3700c49618c06dd85f1e3031082d792022825a"
LONE_HEAD = "ec8f0a01c5924230921626de5b78d36ac0948e30b0af3fe12beb6e835cedf786"
CONFIRM_COST = "0f0edb8465975a687ec83518480733085e2e423a23b4283f76408c9c50b25840"


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--split", type=Path)
    parser.add_argument("--reverse", action="store_true")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--recheck", dest="pin", action="store_const", const=RECHECK)
    variant.add_argument("--prefix-mirror", dest="pin", action="store_const", const=MIRROR)
    variant.add_argument("--drain-scratch", dest="pin", action="store_const", const=DRAIN)
    variant.add_argument("--guard-park", dest="pin", action="store_const", const=PARK)
    variant.add_argument("--occupancy", dest="pin", action="store_const", const=OCCUPANCY)
    variant.add_argument("--reply-spare", dest="pin", action="store_const", const=REPLY)
    variant.add_argument("--armed-idle", dest="pin", action="store_const", const=ARMED)
    variant.add_argument("--head-spare", dest="pin", action="store_const", const=HEAD)
    variant.add_argument("--parent-watch", dest="pin", action="store_const", const=PARENT)
    variant.add_argument("--receive-spare", dest="pin", action="store_const", const=RECEIVE)
    variant.add_argument("--pending-look", dest="pin", action="store_const", const=PENDING_LOOK)
    variant.add_argument("--vacant-probe", dest="pin", action="store_const", const=VACANT_PROBE)
    variant.add_argument("--release-move", dest="pin", action="store_const", const=RELEASE_MOVE)
    variant.add_argument("--move-aligned", dest="pin", action="store_const", const=MOVE_ALIGNED)
    variant.add_argument("--armed-move", dest="pin", action="store_const", const=ARMED_MOVE)
    variant.add_argument("--current-main", dest="pin", action="store_const", const=CURRENT_MAIN)
    variant.add_argument("--fixed-main", dest="pin", action="store_const", const=FIXED_MAIN)
    variant.add_argument("--idle-guard", dest="pin", action="store_const", const=IDLE_GUARD)
    variant.add_argument("--armed-pressure", dest="pin", action="store_const", const=ARMED_PRESSURE)
    variant.add_argument("--one-buffer", dest="pin", action="store_const", const=ONE_BUFFER)
    variant.add_argument("--worker-buffers", dest="pin", action="store_const", const=WORKER_BUFFERS)
    variant.add_argument("--lone-head", dest="pin", action="store_const", const=LONE_HEAD)
    variant.add_argument("--confirm-cost", dest="pin", action="store_const", const=CONFIRM_COST)
    args = parser.parse_args()
    pin = args.pin or PIN
    if args.binary:
        with public.hosts(args.binary.resolve(), pin) as apps:
            if not args.split:
                raise SystemExit(public.gates(apps))
            public.capture(apps, args.split, args.reverse, pin)
    if not args.split:
        parser.error("provide a binary or a split capture")
    raise SystemExit(dispatch.replay(args.split, args.reverse, public.pins(pin)))
