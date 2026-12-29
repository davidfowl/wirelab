"""Check local Markdown links against Git's index and the working tree."""
import posixpath
import re
import subprocess
import sys
from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt


class Page(HTMLParser):
    """Collect GitHub-style heading IDs, explicit anchors and local destinations."""

    def __init__(self, parser, text):
        super().__init__()
        self.anchors = set()
        self.links = []
        headings = set()
        tokens = parser.parse(text)
        for i, block in enumerate(tokens):
            if block.type not in ("inline", "html_block"):
                continue
            self.line = block.map[0] + 1
            self.reset()
            if block.type == "html_block":
                self.feed(block.content)
                continue
            if i and tokens[i - 1].type == "heading_open":
                title = "".join(t.content for t in block.children if t.type in ("text", "code_inline"))
                base = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
                slug = base
                suffix = 0
                while slug in headings:
                    suffix += 1
                    slug = f"{base}-{suffix}"
                headings.add(slug)
                self.anchors.add(slug)
            for token in block.children:
                if token.type == "link_open":
                    self.link(token.attrGet("href"))
                elif token.type == "image":
                    self.link(token.attrGet("src"))
                elif token.type == "html_inline":
                    self.feed(token.content)
                elif token.type in ("softbreak", "hardbreak"):
                    self.line += 1

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id" or (tag == "a" and name == "name"):
                self.anchors.add(value)
            if (tag, name) in (("a", "href"), ("img", "src")):
                self.link(value, self.getpos()[0] - 1)

    def link(self, href, offset=0):
        if href and not re.match(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)", href):
            self.links.append((self.line + offset, href))


def inventory(root):
    # A local build product must never make a link pass on one machine only.
    records = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=root)
    files, modules, directories = set(), set(), {"."}
    for entry in records.decode().split("\0"):
        if not entry:
            continue
        metadata, path = entry.split("\t", 1)
        if metadata.startswith("160000 "):
            modules.add(path)
        elif (root / path).is_file():
            files.add(path)
        else:
            continue
        directories.update(str(parent) for parent in Path(path).parents)

    return files, modules, directories


def resolve(source, path):
    if not path:
        return source
    base = "" if path.startswith("/") else posixpath.dirname(source)
    return posixpath.normpath(posixpath.join(base, path.lstrip("/")))


def check(root):
    files, modules, directories = inventory(root)

    @cache
    def lines(path):
        with (root / path).open("rb") as stream:
            return sum(1 for _ in stream)

    parser = MarkdownIt().enable(["table", "strikethrough"])
    pages = {f: Page(parser, (root / f).read_text(encoding="utf-8"))
             for f in sorted(files) if f.lower().endswith(".md")}
    errors = []
    checked = 0
    for source, page in pages.items():
        for line, href in page.links:
            url = urlsplit(href)
            path = unquote(url.path)
            target = resolve(source, path)
            # Pinned upstream repositories are not part of a normal checkout.
            if any(target == m or target.startswith(m + "/") for m in modules):
                continue
            checked += 1
            where = f"{source}:{line}"
            anchor = unquote(url.fragment)
            if target in directories:
                if not anchor:
                    continue
                target = posixpath.normpath(posixpath.join(target, "README.md"))
                if target not in pages:
                    errors.append(f"{where}: no README for anchor: {href}")
                    continue
            elif target not in files or path.endswith("/"):
                errors.append(f"{where}: missing path: {href}")
                continue

            if match := re.fullmatch(r"L(\d+)(?:-L(\d+))?", anchor):
                first, last = match.groups()
                if not 1 <= int(first) <= int(last or first) <= lines(target):
                    errors.append(f"{where}: invalid line range: {href}")
            elif anchor and target in pages and anchor not in pages[target].anchors:
                errors.append(f"{where}: missing anchor in {target}: {href}")

    for error in errors:
        print(error, file=sys.stderr)
    print(f"{len(pages)} Markdown files, {checked} local links, {len(errors)} broken")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(check(Path.cwd()))
