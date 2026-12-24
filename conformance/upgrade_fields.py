"""The same field values as a GET offer and as a 101 selection (RFC 9110 §7.8)."""
from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class Fields:
    name: str
    values: tuple[bytes, ...]
    server: int
    client: str

    def placements(self, nomination):
        # RFC 9110 §5.3. Preserve order among Upgrade lines. A valid
        # Connection field can precede, interrupt or follow that list.
        lines = [b"Upgrade:" + value + b"\r\n" for value in self.values]
        for i in range(len(lines) + 1):
            name = self.name if not i else f"{self.name}.at{i}"
            yield name, b"".join(lines[:i] + [nomination] + lines[i:])


def cases():
    # Build lists by construction. A mask selects which commas become field
    # boundaries. Never derive the answer by parsing the rendered fields.
    items = {"e": b" \t", "m": b" ChAt/Ab\t", "x": b" other/2 "}
    for length in (1, 2, 3):
        for symbols in product(items, repeat=length):
            server = 101 if "m" in symbols else 403
            client = "101" if [s for s in symbols if s != "e"] == ["m"] else "failed"
            for mask in range(1 << (length - 1)):
                lines = [items[symbols[0]]]
                for i, symbol in enumerate(symbols[1:]):
                    if mask & (1 << i):
                        lines.append(items[symbol])
                    else:
                        lines[-1] += b"," + items[symbol]
                yield Fields(f"list.{''.join(symbols)}.{mask}", tuple(lines), server, client)

    # RFC 9110 §5.6.1.2 leaves the bound to recipients. This profile
    # charges 16 empty members per list, including across field lines.
    for count in (15, 16, 17):
        for split in (False, True):
            lines = ((b"," * 7, b"," * (count - 8) + b"chat/Ab") if split else
                     (b"," * count + b"chat/Ab",))
            yield Fields(f"empty.{count}.{'split' if split else 'single'}", lines,
                         400 if count > 16 else 101, "failed" if count > 16 else "101")

    for label, value in (("name", b"chats/Ab"), ("version", b"chat/ab"), ("bare", b"chat"),
                         ("suffix", b"chat/Abx"), ("prefix", b"chat/A")):
        yield Fields(label, (value,), 403, "failed")

    for label, value in (("no-name", b"/Ab"), ("no-version", b"chat/"), ("slashes", b"chat/Ab/1"),
                         ("before", b"chat /Ab"), ("after", b"chat/\tAb"), ("quoted", b'"chat/Ab"')):
        yield Fields(label, (b"chat/Ab", value), 400, "failed")

    # A valid first match never excuses a malformed later member. Exercise
    # visible ASCII in each token. Comma is a list separator in both slots.
    punctuation = b"!#$%&'*+-.^_`|~"
    for n in range(33, 127):
        byte = bytes([n])
        for part, value in (("name", b"a" + byte + b"b/v"), ("version", b"a/b" + byte + b"v")):
            valid = byte.isalnum() or byte in punctuation or byte == b","
            yield Fields(f"{part}.{n}", (b"chat/Ab", value), 101 if valid else 400, "failed")
