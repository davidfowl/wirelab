"""Exact observer for the live app's chunked SSE body, without extensions or trailers."""
from string import hexdigits

from comparison.boundary.run import read_head

HEX = hexdigits.encode()
COMMENT = b":" + b"x" * 32768 + b"\n"


class Truncated(EOFError):
    """The stream ended with only a prefix of the expected bytes."""


class Events:
    def __init__(self, reader, padded=False):
        self.reader = reader
        self.prefix = COMMENT if padded else b""
        self.number = 0
        self.remaining = 0
        fields = read_head(reader, 200)
        assert fields.get_all("Transfer-Encoding") == ["chunked"]
        assert "Content-Length" not in fields
        assert fields.get_content_type() == "text/event-stream"

    def _expect(self, expected):
        got = self.reader.read(len(expected))
        if got != expected:
            if expected.startswith(got):
                raise Truncated("incomplete event or delimiter")
            raise AssertionError(f"wrong bytes in event {self.number}")

    def _size(self):
        line = self.reader.readline(64)
        if not line.endswith(b"\r\n"):
            # Malformed input must never count as an interrupted writer.
            if len(line) < 64 and line != b"\r" and not line.removesuffix(b"\r").strip(HEX):
                raise Truncated("incomplete size line")
            raise AssertionError(f"bad size line {line!r}")
        digits = line[:-2]
        assert digits and not digits.strip(HEX), line
        return int(digits, 16)

    def event(self):
        # Event and chunk boundaries are independent. The application can
        # split one event across writes or coalesce several in a chunk.
        data = self.prefix + b"data: %d\n\n" % self.number
        while data:
            if not self.remaining:
                self.remaining = self._size()
                assert self.remaining, f"early terminal chunk before event {self.number}"
            length = min(self.remaining, len(data))
            self._expect(data[:length])
            data = data[length:]
            self.remaining -= length
            if not self.remaining:
                self._expect(b"\r\n")
        self.number += 1

    def finish(self):
        assert not self.remaining and self._size() == 0, "extra event data"
        self._expect(b"\r\n")

    def drain(self):
        """At stop there can be extra complete events before the last chunk."""
        while True:
            if not self.remaining:
                self.remaining = self._size()
                if not self.remaining:
                    break
            self.event()
        self._expect(b"\r\n")
        assert self.reader.read(1) == b"", "bytes after the terminal chunk"
        return self.number

    def interrupted(self):
        try:
            while True:
                self.event()
        except (Truncated, ConnectionResetError):
            return
