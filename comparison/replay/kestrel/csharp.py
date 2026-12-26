"""Read just enough C# to copy request strings out of Kestrel's tests.

It knows string literals, interpolated strings, [InlineData] rows and the
arguments of a call. It does not run C#. Anything it cannot read raises, so a
case is never built from a guess.
"""
import re

ESCAPES = {"\\": "\\", '"': '"', "'": "'", "0": "\0", "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
           "t": "\t", "v": "\v"}


class Unreadable(Exception):
    pass


def unescape(text):
    """The value of the inside of a regular C# string literal."""
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = text[i + 1]
        if e in ESCAPES:
            out.append(ESCAPES[e])
            i += 2
        elif e == "x":  # One to four hex digits.
            digits = re.match(r"[0-9a-fA-F]{1,4}", text[i + 2:]).group(0)
            out.append(chr(int(digits, 16)))
            i += 2 + len(digits)
        elif e == "u":
            out.append(chr(int(text[i + 2:i + 6], 16)))
            i += 6
        else:
            raise Unreadable(f"escape \\{e}")
    return "".join(out)


def skip_literal(text, i):
    """If a string or char literal starts at i, return (kind, inside, index after it)."""
    if text.startswith('@"', i):
        j = i + 2
        while True:
            j = text.index('"', j)
            if text.startswith('""', j):
                j += 2
                continue
            return "verbatim", text[i + 2:j], j + 1
    if text.startswith('$"', i):
        j = i + 2
        depth = 0
        while True:
            c = text[j]
            if depth == 0 and c == "\\":
                j += 2
            elif c == "{" and text.startswith("{{", j) and depth == 0:
                j += 2
            elif c == "{":
                depth += 1
                j += 1
            elif c == "}" and depth:
                depth -= 1
                j += 1
            elif c == '"' and depth == 0:
                return "interpolated", text[i + 2:j], j + 1
            elif c == '"':  # A string inside a hole.
                j = skip_literal(text, j)[2]
            else:
                j += 1
    if text[i] == '"':
        j = i + 1
        while text[j] != '"':
            j += 2 if text[j] == "\\" else 1
        return "string", text[i + 1:j], j + 1
    if text[i] == "'":
        j = i + 1
        while text[j] != "'":
            j += 2 if text[j] == "\\" else 1
        return "char", text[i + 1:j], j + 1
    return None


def arguments(text, open_paren):
    """Split the arguments of the call whose '(' is at open_paren. Returns (list, index after ')')."""
    assert text[open_paren] == "("
    args = []
    depth = 0
    start = open_paren + 1
    i = open_paren
    while True:
        literal = skip_literal(text, i) if text[i] in "\"'@$" else None
        if literal:
            i = literal[2]
            continue
        if text.startswith("//", i):
            # Blank out the comment so it does not end up inside an argument.
            end = text.index("\n", i)
            text = text[:i] + " " * (end - i) + text[end:]
            continue
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                last = text[start:i].strip()
                if last:
                    args.append(last)
                return args, i + 1
        elif c == "," and depth == 1:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1


def split_plus(expr):
    parts = []
    depth = 0
    start = 0
    i = 0
    while i < len(expr):
        literal = skip_literal(expr, i) if expr[i] in "\"'@$" else None
        if literal:
            i = literal[2]
            continue
        c = expr[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "+" and depth == 0:
            parts.append(expr[start:i].strip())
            start = i + 1
        i += 1
    parts.append(expr[start:].strip())
    return parts


def evaluate(expr, env=None):
    """The value of a simple C# expression: literals, names in env, + and string interpolation."""
    env = env or {}
    expr = expr.strip()
    parts = split_plus(expr)
    if len(parts) > 1:
        return "".join(str(evaluate(part, env)) for part in parts)
    if expr in env:
        return env[expr]
    if expr == "null":
        return None
    if expr == "string.Empty":
        return ""
    if re.fullmatch(r"-?\d+", expr):
        return int(expr)
    literal = skip_literal(expr, 0) if expr[:1] in "\"'@$" else None
    if literal and literal[2] == len(expr):
        kind, inside, _ = literal
        if kind in ("string", "char"):
            return unescape(inside)
        if kind == "verbatim":
            return inside.replace('""', '"')
        out = []
        i = 0
        while i < len(inside):
            c = inside[i]
            if inside.startswith("{{", i) or inside.startswith("}}", i):
                out.append(c)
                i += 2
            elif c == "{":
                depth = 1
                j = i + 1
                while depth:
                    depth += {"{": 1, "}": -1}.get(inside[j], 0)
                    j += 1
                out.append(str(evaluate(inside[i + 1:j - 1], env)))
                i = j
            elif c == "\\":
                digits = re.match(r"\\(x[0-9a-fA-F]{1,4}|u[0-9a-fA-F]{4}|.)", inside[i:]).group(0)
                out.append(unescape(digits))
                i += len(digits)
            else:
                out.append(c)
                i += 1
        return "".join(out)
    made = re.fullmatch(r"new string\('(.)', (\w+)\)", expr)
    if made:
        return made.group(1) * int(evaluate(made.group(2), env))
    raise Unreadable(expr)


class Source:
    def __init__(self, tree, path):
        self.path = path
        self.text = (tree / path).read_text(encoding="utf-8-sig")
        self.lines = [""] + self.text.split("\n")
        self.starts = [0, 0]
        for line in self.lines[1:]:
            self.starts.append(self.starts[-1] + len(line) + 1)

    def line_of(self, offset):
        lo, hi = 1, len(self.lines) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def span(self, lo, hi):
        """Character offsets of a line range."""
        return self.starts[lo], self.starts[hi + 1] - 1

    def method(self, name):
        """(first attribute line, declaration line, last line) of a test method."""
        hits = [n for n in range(1, len(self.lines))
                if re.match(rf"\s+public (static )?(async )?(Task|void) {name}\(", self.lines[n])]
        if len(hits) != 1:
            raise SystemExit(f"{self.path}: {len(hits)} methods named {name}")
        decl = hits[0]
        indent = re.match(r"\s*", self.lines[decl]).group(0)
        end = next(n for n in range(decl + 1, len(self.lines)) if self.lines[n] == indent + "}")
        first = decl
        while re.match(r"\s*(\[|//|$)", self.lines[first - 1]) and self.lines[first - 1].strip():
            first -= 1
        return first, decl, end

    def member(self, name):
        """(first line, last line) of a static property, such as a data set."""
        hits = [n for n in range(1, len(self.lines))
                if re.match(rf"\s+public static [\w<>\[\], ()]+ {name}\b", self.lines[n])]
        if len(hits) != 1:
            raise SystemExit(f"{self.path}: {len(hits)} members named {name}")
        first = hits[0]
        last = next((n - 1 for n in range(first + 1, len(self.lines))
                     if re.match(r"\s+(public|private|internal) ", self.lines[n])), len(self.lines) - 1)
        while not self.lines[last].strip() or self.lines[last].strip().startswith(("//", "[")):
            last -= 1
        return first, last

    def parameters(self, decl):
        open_paren = self.starts[decl] + self.lines[decl].index("(")
        return [re.sub(r"#pragma.*", "", arg).split()[-1] for arg in arguments(self.text, open_paren)[0]
                if arg and not arg.startswith("#")]

    def inline_data(self, first, decl, env=None):
        """The [InlineData] rows above a method, each a list of values."""
        rows = []
        for n in range(first, decl):
            at = self.lines[n].find("[InlineData(")
            if at >= 0:
                open_paren = self.starts[n] + at + len("[InlineData")
                rows.append((n, [evaluate(arg, env) for arg in arguments(self.text, open_paren)[0]]))
        return rows

    def strings(self, lo, hi, first_per_line=False):
        """Regular string literals in a line range, in order, as (line, value). Comments are skipped."""
        out = []
        begin, end = self.span(lo, hi)
        i = begin
        seen_on = None
        while i < end:
            if self.text.startswith("//", i):
                i = self.text.index("\n", i)
                continue
            literal = skip_literal(self.text, i) if self.text[i] in "\"'@$" else None
            if not literal:
                i += 1
                continue
            line = self.line_of(i)
            if literal[0] == "string" and not (first_per_line and seen_on == line):
                out.append((line, unescape(literal[1])))
            seen_on = line
            i = literal[2]
        return out

    def calls(self, lo, hi, pattern):
        """Calls in a line range whose text before '(' matches pattern. Yields (match, line, args)."""
        begin, end = self.span(lo, hi)
        for match in re.finditer(pattern, self.text[begin:end]):
            at = begin + match.end() - 1
            yield match, self.line_of(begin + match.start()), arguments(self.text, at)[0]
