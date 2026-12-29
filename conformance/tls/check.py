"""Check the TLS kit itself.

    python3 -m conformance.tls.check

A careful client passes every case. Each careless one fails the cases that are there for it, so
no case is refused only because our server is wrong."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile

from conformance.tls.cases import CASES
from conformance.tls.certificates import make
from conformance.tls.client import CARELESS
from conformance.tls.run import check

CLIENT = [sys.executable, "-I", "-W", "ignore", str(Path(__file__).with_name("client.py"))]
NAMES = {"two labels for a wildcard", "no label for a wildcard", "another name", "the name is only in the subject",
         "an address that the certificate lacks", "an address written as a name"}
STOPS = {case.name for case in CASES if case.stop}
OLD = {"only TLS 1.1", "only CBC", "only a key exchange without forward secrecy"}
REFUSED = {case.name for case in CASES if case.expect == "refused"}
# What each careless client must fail. For the last two that is every case that gets as far as a request.
FAILS = {
    "trust": REFUSED - STOPS - OLD,
    "name": NAMES,
    "old": OLD | {"an RSA key of 1024 bits"},
    "cut": {"cut where the close message belongs", "cut where the close message belongs, TLS 1.2"},
    "early": {"the close message before the length is reached"},
    "wait": {case.name for case in CASES if case.stop == "stall"},
    "h2": {"a server that would rather speak HTTP/2"},
    "silent": {case.name for case in CASES if case.expect != "refused" and case.host != "127.0.0.1"} | NAMES,
    "hasty": {case.name for case in CASES} - STOPS - OLD,
}


def main():
    assert set(FAILS) == set(CARELESS)
    # Every case that must be refused is passed through by somebody, except those that never begin.
    assert set().union(*(FAILS[how] for how in ("trust", "old"))) == REFUSED - STOPS
    assert {case.at for case in CASES if case.stop} == {"hello", "flight"}
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(3) as pool:
        make(folder)

        def fails(how):
            client = CLIENT + (["--careless", how] if how else [])
            return {name for name, complaint in check(client, folder=folder).items() if complaint}

        for how, found in zip(("", *FAILS), pool.map(fails, ("", *FAILS))):
            wanted = FAILS.get(how, set())
            if found != wanted:
                raise SystemExit(f"{how or 'careful'}: missed {sorted(wanted - found)}, and complained of {sorted(found - wanted)}")
            print(f"ok   {f'a client that {CARELESS[how]} fails {len(found)}' if how else 'a careful client passes all'} of {len(CASES)} cases")


if __name__ == "__main__":
    main()
